"""Walk-forward backtest: for each test season, tune and fit on earlier seasons only.

    python -m nbabet.backtest --first 2007-08 --start 2012-13 --end 2024-25

For test season T:
  - Elo settings (K, home advantage, carryover) are picked by log loss on seasons
    first+1 .. T-1. Elo ratings themselves are always pre-game, so running the
    rating engine through T is fine; only the *choice* of settings must exclude T.
  - The logistic regression is fit on seasons first+1 .. T-1 ("all") and on the last
    `recent` of those ("recent").
  - T is scored once against the betting market for T.
"""

import argparse
import itertools

import numpy as np
import pandas as pd

from nbabet import PROCESSED_DIR
from nbabet.baseline import ELO_GRID, calibration, fit_logreg, load_history
from nbabet.build_dataset import build_season
from nbabet.elo import EloParams, run_elo
from nbabet.features import FEATURES, model_matrix
from nbabet.games import season_label
from nbabet.market import log_loss

MODELS = {
    "home_rate": "home win rate",
    "p_elo": "Elo",
    "p_lr_all": "Elo+LR (all)",
    "p_lr_recent": "Elo+LR (recent)",
    "p_home_market": "market",
}


def elo_runs(games: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Run every Elo setting once over the full history (ratings are pre-game, so
    this leaks nothing); folds then pick a setting using earlier seasons only."""
    base = run_elo(games, EloParams())
    runs = {}
    for k, hfa, carry in itertools.product(*ELO_GRID.values()):
        params = EloParams(k=k, home_adv=hfa, carryover=carry)
        rated = run_elo(games, params)
        assert (rated["game_id"].values == base["game_id"].values).all()
        runs[params] = (rated["p_elo"].to_numpy(), rated["elo_diff"].to_numpy())
    return base, runs


def run_fold(base: pd.DataFrame, runs: dict, train_seasons: list[str], test_season: str,
             recent: int, market: pd.DataFrame) -> tuple[pd.DataFrame, EloParams]:
    in_train = base["season"].isin(train_seasons).to_numpy()
    y_train = base.loc[in_train, "home_win"].to_numpy()
    best = min(runs, key=lambda p: log_loss(y_train, runs[p][0][in_train]))

    frame = base.copy()
    frame["p_elo"], frame["elo_diff"] = runs[best]
    train = frame[in_train]
    recent_train = train[train["season"].isin(train_seasons[-recent:])]
    test = frame[frame["season"] == test_season].copy()

    X = model_matrix(test)[FEATURES]
    test["p_lr_all"] = fit_logreg(train).predict_proba(X)[:, 1]
    test["p_lr_recent"] = fit_logreg(recent_train).predict_proba(X)[:, 1]
    test["home_rate"] = recent_train["home_win"].mean()
    test = test.merge(market[["game_id", "p_home_market", "p_home_spread", "p_source"]],
                      on="game_id", how="left", validate="one_to_one")
    if test["p_home_market"].isna().any():
        raise ValueError(f"{test_season}: games without a market probability")
    return test, best


def season_table(preds: pd.DataFrame, chosen: dict) -> pd.DataFrame:
    rows = []
    for season, g in preds.groupby("season", sort=True):
        y = g["home_win"]
        row = {"season": season, "games": len(g)}
        row.update({label: log_loss(y, g[col]) for col, label in MODELS.items()})
        has_spread = g["p_home_spread"].notna()
        row["market (spread)"] = log_loss(y[has_spread], g.loc[has_spread, "p_home_spread"])
        row["gap"] = row["Elo+LR (recent)"] - row["market"]
        row["market from ML"] = f"{(g['p_source'] == 'moneyline').mean():.0%}"
        p = chosen[season]
        row["Elo K/HFA/carry"] = f"{p.k:g}/{p.home_adv:g}/{p.carryover:g}"
        rows.append(row)
    return pd.DataFrame(rows)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--first", default="2007-08", help="warm-up season (never scored or fit)")
    ap.add_argument("--start", default="2012-13", help="first test season")
    ap.add_argument("--end", default="2024-25", help="last test season")
    ap.add_argument("--recent", type=int, default=3)
    args = ap.parse_args(argv)

    first, start, end = int(args.first[:4]), int(args.start[:4]), int(args.end[:4])
    if start - first < args.recent + 1:
        raise SystemExit("--start must leave at least --recent training seasons after --first")

    games = load_history(args.first, args.end)
    print(f"{len(games)} games, {args.first}..{args.end}; running {np.prod([len(v) for v in ELO_GRID.values()])} Elo settings")
    base, runs = elo_runs(games)

    folds, chosen = [], {}
    for year in range(start, end + 1):
        season = season_label(year)
        train_seasons = [season_label(y) for y in range(first + 1, year)]
        market, report, _ = build_season(season)
        if report.match_rate < 1.0:
            print(f"warning: {season} odds match rate {report.match_rate:.1%}")
        test, best = run_fold(base, runs, train_seasons, season, args.recent, market)
        folds.append(test)
        chosen[season] = best

    preds = pd.concat(folds, ignore_index=True)
    table = season_table(preds, chosen)
    pd.set_option("display.width", 200)
    print("\n=== log loss by test season (lower is better) ===")
    print(table.round(4).to_string(index=False))

    y = preds["home_win"]
    pooled = pd.Series({label: log_loss(y, preds[col]) for col, label in MODELS.items()})
    has_spread = preds["p_home_spread"].notna()
    pooled["market (spread only)"] = log_loss(y[has_spread], preds.loc[has_spread, "p_home_spread"])
    both = has_spread & (preds["p_source"] == "moneyline")
    ml_ll = log_loss(y[both], preds.loc[both, "p_home_market"])
    sp_ll = log_loss(y[both], preds.loc[both, "p_home_spread"])
    print(f"\n=== pooled over {len(table)} seasons, {len(preds)} games ===")
    print(pooled.round(4).to_string())

    print(f"\nbenchmark check on {both.sum()} games with both lines: moneyline {ml_ll:.4f}, "
          f"spread-derived {sp_ll:.4f} (difference {sp_ll - ml_ll:+.4f})")

    recent_wins = (table["Elo+LR (recent)"] < table["Elo+LR (all)"]).sum()
    lr_beats_elo = (table["Elo+LR (recent)"] < table["Elo"]).sum()
    print(f"\nrecent-window regression beats all-seasons regression in {recent_wins}/{len(table)} seasons")
    print(f"regression (recent) beats raw Elo in {lr_beats_elo}/{len(table)} seasons")
    print(f"gap to market: mean {table['gap'].mean():+.4f}, "
          f"min {table['gap'].min():+.4f} ({table.loc[table['gap'].idxmin(), 'season']}), "
          f"max {table['gap'].max():+.4f} ({table.loc[table['gap'].idxmax(), 'season']})")

    print("\n=== pooled calibration: Elo+LR (recent) ===")
    print(calibration(y, preds["p_lr_recent"]).to_string())
    print("\n=== pooled calibration: market ===")
    print(calibration(y, preds["p_home_market"]).to_string())

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    preds_out, table_out = PROCESSED_DIR / "backtest_predictions.csv", PROCESSED_DIR / "backtest_by_season.csv"
    keep = ["game_id", "season", "date", "home", "away", "home_pts", "away_pts", "home_win", "neutral_site",
            "home_rest", "away_rest", "elo_diff", "p_elo", "p_lr_all", "p_lr_recent", "home_rate",
            "p_home_market", "p_home_spread", "p_source"]
    preds[keep].to_csv(preds_out, index=False, date_format="%Y-%m-%d")
    table.to_csv(table_out, index=False)
    print(f"\nwrote {preds_out.name}, {table_out.name} to data/processed/")


if __name__ == "__main__":
    main()
