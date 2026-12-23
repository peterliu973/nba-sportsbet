"""Step 4: turn model probabilities into betting lines and compare them with the market.

    python -m nbabet.lines

    python -m nbabet.lines --model injury   # 2020-21 on, with the injury report feature

Reads the walk-forward predictions from `python -m nbabet.backtest` and, for every
test game, builds:
  - a fair moneyline (American odds, no margin) and a vigged one, using the market's
    average hold from earlier seasons
  - a point spread, by inverting the market's spread <-> win-probability mapping
    (fit on earlier seasons only)
Then it measures how far those lines are from the real ones, where they miss, and
whether betting the disagreements would have made money.
"""

import argparse

import numpy as np
import pandas as pd

from nbabet import PROCESSED_DIR
from nbabet.market import SpreadModel, american_to_prob, fit_spread_model
from nbabet.odds import download_odds, read_odds_csv

MODEL_COL = "p_lr_recent"  # Elo + logistic regression, recent-seasons window
INJURY_COL = "p_injury"    # same plus the injury-report feature (nbabet.injury_model)
SPREAD_JUICE = -110        # standard price on both sides of a spread


# ---------- conversions ----------

def prob_to_american(p) -> np.ndarray:
    """Win probability -> American odds (0.6 -> -150, 0.4 -> +150). No rounding."""
    p = np.asarray(p, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(p >= 0.5, -100.0 * p / (1.0 - p), 100.0 * (1.0 - p) / p)


def american_to_decimal(odds) -> np.ndarray:
    """Total return per unit staked, including the stake (-110 -> 1.909, +150 -> 2.5)."""
    o = np.asarray(odds, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(o < 0, 1.0 + 100.0 / -o, 1.0 + o / 100.0)


def add_vig(p_home, hold: float) -> tuple[np.ndarray, np.ndarray]:
    """Spread the bookmaker's hold proportionally over both sides, so the implied
    probabilities sum to 1 + hold. Returns vigged American odds (home, away)."""
    p_home = np.asarray(p_home, dtype=float)
    ph = np.clip(p_home * (1 + hold), 1e-6, 0.999)
    pa = np.clip((1 - p_home) * (1 + hold), 1e-6, 0.999)
    return prob_to_american(ph), prob_to_american(pa)


def prob_to_spread(p, model: SpreadModel) -> np.ndarray:
    """Inverse of SpreadModel.predict: the home spread that implies probability p."""
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return (np.log(p / (1 - p)) - model.intercept) / model.slope


def round_half(x) -> np.ndarray:
    """Round to the nearest half point, as books post spreads."""
    return np.round(np.asarray(x, dtype=float) * 2) / 2


def market_hold(raw_odds: pd.DataFrame, before_season: int) -> float:
    """Average moneyline overround in seasons before `before_season` (end year)."""
    df = raw_odds[raw_odds["season"] < before_season].dropna(subset=["moneyline_home", "moneyline_away"])
    df = df[(df["moneyline_home"].abs() >= 100) & (df["moneyline_away"].abs() >= 100)]
    return float(np.mean(american_to_prob(df["moneyline_home"]) + american_to_prob(df["moneyline_away"]) - 1))


def ats_result(home_margin, home_spread) -> np.ndarray:
    """+1 home covers, -1 away covers, 0 push. home_spread is negative when home is favored."""
    return np.sign(np.asarray(home_margin, float) + np.asarray(home_spread, float))


# ---------- building the lines ----------

def build_lines(preds: pd.DataFrame, raw_odds: pd.DataFrame, model_col: str = MODEL_COL) -> pd.DataFrame:
    rows = []
    for season, g in preds.groupby("season", sort=True):
        end_year = int(season[:4]) + 1
        spread_model = fit_spread_model(raw_odds, before_season=end_year)
        hold = market_hold(raw_odds, before_season=end_year)
        p = g[model_col].to_numpy()
        vig_home, vig_away = add_vig(p, hold)
        out = pd.DataFrame({
            "game_id": g["game_id"], "season": season, "date": g["date"],
            "home": g["home"], "away": g["away"],
            "home_margin": g["home_pts"] - g["away_pts"],
            "p_model": p,
            "model_spread": prob_to_spread(p, spread_model),
            "market_spread": g["home_spread"],
            "model_ml_home_fair": np.round(prob_to_american(p)),
            "model_ml_away_fair": np.round(prob_to_american(1 - p)),
            "model_ml_home": np.round(vig_home),
            "model_ml_away": np.round(vig_away),
            "market_ml_home": g["ml_home"],
            "market_ml_away": g["ml_away"],
            "p_market": g["p_home_market"],
            "home_rest": g["home_rest"], "away_rest": g["away_rest"],
            "hold_used": hold,
        })
        rows.append(out)
    lines = pd.concat(rows, ignore_index=True)
    lines["model_spread_line"] = round_half(lines["model_spread"])
    lines["spread_diff"] = lines["model_spread"] - lines["market_spread"]  # < 0: model likes home more
    return lines


# ---------- comparisons ----------

def rmse(a, b) -> float:
    return float(np.sqrt(np.mean((np.asarray(a, float) - np.asarray(b, float)) ** 2)))


def spread_summary(df: pd.DataFrame) -> dict:
    """How far the model's spread is from the market's, and which predicts the margin better.
    A spread of -6 predicts a home win by 6, so predicted margin = -spread."""
    d = df.dropna(subset=["market_spread"])
    diff = d["spread_diff"].abs()
    return {
        "games": len(d),
        "mean abs diff (pts)": diff.mean(),
        "within 1 pt": (diff <= 1).mean(),
        "within 3 pts": (diff <= 3).mean(),
        "mean signed diff": d["spread_diff"].mean(),
        "margin RMSE model": rmse(-d["model_spread"], d["home_margin"]),
        "margin RMSE market": rmse(-d["market_spread"], d["home_margin"]),
    }


def by_group(df: pd.DataFrame, key: pd.Series) -> pd.DataFrame:
    rows = {name: spread_summary(g) for name, g in df.groupby(key, observed=True, sort=False)}
    out = pd.DataFrame(rows).T
    out["RMSE gap"] = out["margin RMSE model"] - out["margin RMSE market"]
    return out[["games", "mean abs diff (pts)", "mean signed diff", "margin RMSE model",
                "margin RMSE market", "RMSE gap"]]


def season_phase(dates: pd.Series) -> pd.Series:
    month = pd.to_datetime(dates).dt.month
    return pd.Series(np.select([month.isin([10, 11]), month.isin([12, 1, 2]), month.isin([3, 4])],
                               ["Oct-Nov", "Dec-Feb", "Mar-Apr"], "other (2020 restart)"), index=dates.index)


def season_end(df: pd.DataFrame) -> pd.Series:
    """Days before the last day of the regular season. Teams that are locked into a seed
    (or out of the race) rest starters at the end, which the market sees and Elo can't."""
    dates = pd.to_datetime(df["date"])
    days_left = (dates.groupby(df["season"]).transform("max") - dates).dt.days
    return pd.Series(np.select([days_left <= 2, days_left <= 6], ["final 3 days", "days 4-7 from end"],
                               "rest of season"), index=df.index)


def rest_situation(df: pd.DataFrame) -> pd.Series:
    return pd.Series(np.select([(df["home_rest"] == 1) & (df["away_rest"] == 1), df["home_rest"] == 1,
                                df["away_rest"] == 1], ["both on b2b", "home on b2b", "away on b2b"], "neither on b2b"),
                     index=df.index)


def favorite_size(df: pd.DataFrame) -> pd.Series:
    return pd.cut(df["market_spread"].abs(), [-0.1, 3, 6, 10, 30],
                  labels=["0-3 pts", "3.5-6 pts", "6.5-10 pts", "10.5+ pts"])


def team_bias(df: pd.DataFrame, top: int = 8) -> pd.DataFrame:
    """Per team-season: how many points the model over- (+) or under-rates the team vs. the market."""
    d = df.dropna(subset=["market_spread"])
    # spread_diff > 0 means the model gives home fewer points than the market: it rates home lower.
    home = pd.DataFrame({"season": d["season"], "team": d["home"], "underrate": d["spread_diff"]})
    away = pd.DataFrame({"season": d["season"], "team": d["away"], "underrate": -d["spread_diff"]})
    t = pd.concat([home, away]).groupby(["season", "team"])["underrate"].agg(["mean", "size"])
    t = t.rename(columns={"mean": "pts model rates team below market", "size": "games"})
    return t.reindex(t["pts model rates team below market"].abs().sort_values(ascending=False).index).head(top)


def spread_bets(df: pd.DataFrame, thresholds=(0.5, 1, 2, 3, 4)) -> pd.DataFrame:
    """Bet the side the model prefers at the market spread and -110, when the model's
    spread differs from the market's by at least `threshold` points. Flat 1-unit bets."""
    d = df.dropna(subset=["market_spread"])
    win_payout = american_to_decimal(SPREAD_JUICE) - 1
    rows = []
    for t in thresholds:
        pick = d[d["spread_diff"].abs() >= t]
        side = np.where(pick["spread_diff"] < 0, 1, -1)          # +1 home, -1 away
        res = ats_result(pick["home_margin"], pick["market_spread"]) * side
        profit = np.where(res > 0, win_payout, np.where(res < 0, -1.0, 0.0))
        decided = (res != 0).sum()
        rows.append({"min disagreement (pts)": t, "bets": len(pick), "wins": int((res > 0).sum()),
                     "losses": int((res < 0).sum()), "pushes": int((res == 0).sum()),
                     "win %": (res > 0).sum() / decided if decided else np.nan,
                     "ROI": profit.mean() if len(pick) else np.nan,
                     "ROI 95% +/-": 1.96 * profit.std(ddof=1) / np.sqrt(len(pick)) if len(pick) > 1 else np.nan})
    return pd.DataFrame(rows)


def moneyline_bets(df: pd.DataFrame, thresholds=(0.0, 0.02, 0.05, 0.10)) -> pd.DataFrame:
    """Bet whichever side has the higher expected value at the market's moneyline price,
    when the model's expected value per unit is at least `threshold`."""
    d = df.dropna(subset=["market_ml_home", "market_ml_away"])
    d = d[(d["market_ml_home"].abs() >= 100) & (d["market_ml_away"].abs() >= 100)]
    dec_h, dec_a = american_to_decimal(d["market_ml_home"]), american_to_decimal(d["market_ml_away"])
    ev_h = d["p_model"] * dec_h - 1
    ev_a = (1 - d["p_model"]) * dec_a - 1
    bet_home = ev_h >= ev_a
    ev = np.where(bet_home, ev_h, ev_a)
    home_won = d["home_margin"] > 0
    profit_all = np.where(bet_home, np.where(home_won, dec_h - 1, -1.0), np.where(~home_won, dec_a - 1, -1.0))
    rows = []
    for t in thresholds:
        m = ev >= t
        profit = profit_all[m]
        rows.append({"min model edge": t, "bets": int(m.sum()), "avg model edge": ev[m].mean() if m.any() else np.nan,
                     "ROI": profit.mean() if m.any() else np.nan,
                     "ROI 95% +/-": 1.96 * profit.std(ddof=1) / np.sqrt(m.sum()) if m.sum() > 1 else np.nan})
    return pd.DataFrame(rows)


def american_str(x) -> str:
    return "" if pd.isna(x) else (f"+{x:.0f}" if x > 0 else f"{x:.0f}")


def sample_card(df: pd.DataFrame, date: str | None = None) -> pd.DataFrame:
    """One day's games, my line next to the market's."""
    date = date or df["date"].max()
    d = df[df["date"] == date]
    return pd.DataFrame({
        "matchup": d["away"] + " @ " + d["home"],
        "my P(home)": (d["p_model"] * 100).round(1).astype(str) + "%",
        "my spread": d["model_spread_line"].map(lambda x: f"{x:+.1f}"),
        "market spread": d["market_spread"].map(lambda x: f"{x:+.1f}"),
        "my ML (home/away)": d["model_ml_home"].map(american_str) + " / " + d["model_ml_away"].map(american_str),
        "result": d["home"] + " " + d["home_margin"].map(lambda m: f"{m:+d}"),
    })


def compare_models(base: pd.DataFrame, injury: pd.DataFrame) -> None:
    """Base vs. injury-aware lines on the same games."""
    rows = {}
    for name, df in (("base", base), ("with injury report", injury)):
        r = spread_summary(df)
        bets = spread_bets(df, thresholds=(0.5, 3)).set_index("min disagreement (pts)")
        r["ATS win % (0.5+ pts)"] = bets.loc[0.5, "win %"]
        r["ATS ROI (0.5+ pts)"] = bets.loc[0.5, "ROI"]
        r["ATS win % (3+ pts)"] = bets.loc[3, "win %"]
        r["bets (3+ pts)"] = bets.loc[3, "bets"]
        rows[name] = r
    print("=== base vs. injury-aware lines, same games ===")
    print(pd.DataFrame(rows).to_string())
    print()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--card-date", help="date for the sample line card (default: last test date)")
    ap.add_argument("--model", choices=["base", "injury"], default="base",
                    help="base: Elo + rest, all test seasons; injury: plus the injury report (2020-21 on)")
    args = ap.parse_args(argv)

    preds_path = PROCESSED_DIR / "backtest_predictions.csv"
    if not preds_path.exists():
        raise SystemExit("Run `python -m nbabet.backtest` first.")
    preds = pd.read_csv(preds_path, dtype={"game_id": str})
    raw_odds = read_odds_csv(download_odds())
    pd.set_option("display.width", 200)
    pd.set_option("display.float_format", lambda x: f"{x:.3f}")

    model_col, out_name = MODEL_COL, "lines.csv"
    if args.model == "injury":
        inj_path = PROCESSED_DIR / "injury_predictions.csv"
        if not inj_path.exists():
            raise SystemExit("Run `python -m nbabet.injury_model` first.")
        inj = pd.read_csv(inj_path, dtype={"game_id": str})[["game_id", INJURY_COL]]
        preds = preds.merge(inj, on="game_id", how="inner", validate="one_to_one")
        model_col, out_name = INJURY_COL, "lines_injury.csv"
        compare_models(build_lines(preds, raw_odds, MODEL_COL), build_lines(preds, raw_odds, INJURY_COL))

    lines = build_lines(preds, raw_odds, model_col)
    print(f"model: {model_col} ({len(lines)} games, {lines['season'].min()}..{lines['season'].max()})")

    print("\n=== spread: my line vs. the market ===")
    print(pd.Series(spread_summary(lines)).to_string())
    print("\n=== by season ===")
    print(by_group(lines, lines["season"]).to_string())

    print("\n=== where the model misses (RMSE gap = how much worse my spread predicts the margin) ===")
    for title, key in [("rest", rest_situation(lines)), ("season phase", season_phase(lines["date"])),
                       ("end of season", season_end(lines)),
                       ("favorite size (market)", favorite_size(lines))]:
        print(f"\n-- {title} --")
        print(by_group(lines, key).to_string())
    print("\n-- team-seasons where the model and market disagree most --")
    print(team_bias(lines).to_string())

    print("\n-- biggest single-game disagreements --")
    big = lines.reindex(lines["spread_diff"].abs().sort_values(ascending=False).index).head(10)
    print(big[["date", "away", "home", "model_spread_line", "market_spread", "home_margin"]].to_string(index=False))

    print("\n=== would betting the disagreements have made money? ===")
    print("spread bets at -110 (break-even win rate 52.4%):")
    print(spread_bets(lines).to_string(index=False))
    print("\nmoneyline bets at market prices (seasons with moneylines):")
    print(moneyline_bets(lines).to_string(index=False))

    print(f"\n=== line card: {args.card_date or lines['date'].max()} ===")
    print(sample_card(lines, args.card_date).to_string(index=False))

    out = PROCESSED_DIR / out_name
    lines.to_csv(out, index=False)
    print(f"\nwrote data/processed/{out.name}")


if __name__ == "__main__":
    main()
