"""Does the official injury report improve the model? A walk-forward test.

    python -m nbabet.injuries --season 2019-20 ... --season 2024-25   # first
    python -m nbabet.injury_model

Injury reports start in 2019, so the test seasons are 2020-21 .. 2024-25. For test
season T:
  - Elo settings are chosen on 2008-09 .. T-1, exactly as in the main backtest.
  - Status weights (how often a player listed Out / Doubtful / Questionable / ...
    actually sat) are estimated on 2019-20 .. T-1.
  - Logistic regressions are fit on the same games, 2019-20 .. T-1: the five
    baseline features, and the baseline plus one injury feature.
The injury feature for a game is (home team's missing value - away team's missing
value), where a team's missing value is the sum over its listed players of
status weight x that player's recent contribution (see nbabet.players).
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from nbabet import PROCESSED_DIR
from nbabet.backtest import elo_runs
from nbabet.baseline import load_history
from nbabet.build_dataset import build_season
from nbabet.features import FEATURES, model_matrix
from nbabet.games import season_label
from nbabet.market import log_loss
from nbabet.players import (STATUS_ORDER, attach_contributions, contributions, fetch_player_logs,
                            match_report_players, missing_value, status_weights)

INJ_FIRST, TEST_FIRST, TEST_LAST = 2019, 2020, 2024
ELO_FIRST = 2007  # warm-up season of the main backtest
# Column names in injury_predictions.csv. p_injury is the model used for lines and the page.
OUTPUT_NAMES = {"base": "p_base", "+inj value": "p_injury", "+inj minutes": "p_injury_minutes"}
VARIANTS = {
    "base": [],
    "+inj value": ["inj_value"],
    "+inj minutes": ["inj_minutes"],
}


def seasons(first: int, last: int) -> list[str]:
    return [season_label(y) for y in range(first, last + 1)]


def load_rows(games: pd.DataFrame, logs: pd.DataFrame, contrib: pd.DataFrame) -> pd.DataFrame:
    """All injury-report lines for the chosen pre-tip reports, matched to player ids and
    contributions."""
    rows = pd.concat([pd.read_csv(PROCESSED_DIR / f"injuries_{s}.csv", dtype={"game_id": str})
                      for s in seasons(INJ_FIRST, TEST_LAST)], ignore_index=True)
    rows = rows.merge(games[["game_id", "season"]], on="game_id", how="left", validate="many_to_one")
    rows = match_report_players(rows, logs)
    return attach_contributions(rows, contrib)


def game_features(games: pd.DataFrame, rows: pd.DataFrame, weights: pd.Series) -> pd.DataFrame:
    players = rows[rows["status"] != "NOT YET SUBMITTED"]
    out = games[["game_id", "home", "away"]].copy()
    for col in ("value", "minutes"):
        miss = missing_value(players, weights, col).set_index(["game_id", "team_code"])[f"missing_{col}"]
        home = pd.Series(list(zip(out["game_id"], out["home"]))).map(miss).fillna(0.0).to_numpy()
        away = pd.Series(list(zip(out["game_id"], out["away"]))).map(miss).fillna(0.0).to_numpy()
        out[f"home_missing_{col}"], out[f"away_missing_{col}"] = home, away
    # scaled so a coefficient reads "per 10 Game Score points" / "per 48 minutes"
    out["inj_value"] = (out["home_missing_value"] - out["away_missing_value"]) / 10.0
    out["inj_minutes"] = (out["home_missing_minutes"] - out["away_missing_minutes"]) / 48.0
    return out.drop(columns=["home", "away"])


def fit(train: pd.DataFrame, cols: list[str]) -> LogisticRegression:
    return LogisticRegression(alpha=0.0).fit(design(train, cols), train["home_win"])


def design(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    X = model_matrix(df)[FEATURES]
    for c in cols:
        X[c] = df[c].to_numpy()
    return X


def paired(y, p_a, p_b) -> tuple[float, float]:
    """Mean per-game log-loss improvement of b over a, and its standard error."""
    y, p_a, p_b = map(np.asarray, (y, p_a, p_b))
    ll = lambda p: -(y * np.log(p) + (1 - y) * np.log(1 - p))
    d = ll(p_a) - ll(p_b)
    return d.mean(), d.std(ddof=1) / np.sqrt(len(d))


def main() -> None:
    games = load_history(season_label(ELO_FIRST), season_label(TEST_LAST))
    print(f"{len(games)} games; running Elo settings", flush=True)
    base, runs = elo_runs(games)

    logs = pd.concat([fetch_player_logs(s) for s in seasons(INJ_FIRST - 1, TEST_LAST)], ignore_index=True)
    contrib = contributions(logs, games[games["season"] >= season_label(INJ_FIRST - 1)])
    rows = load_rows(games, logs, contrib)

    players = rows[rows["status"] != "NOT YET SUBMITTED"]
    print(f"\n{len(players)} player lines from pre-tip reports; "
          f"{players['player_id'].notna().mean():.1%} matched to a player who has played for that team")
    real = players[players["value"] > 0]
    print(f"{len(real)} lines are players with a recent contribution "
          f"(the rest: two-way / G League / long-term absences with nothing left to lose)")
    unmatched = players[players["player_id"].isna()]
    print("most frequent unmatched names:", unmatched["player"].value_counts().head(8).to_dict())

    covers = pd.concat([pd.read_csv(PROCESSED_DIR / f"injury_cover_{s}.csv", dtype={"game_id": str})
                        for s in seasons(INJ_FIRST, TEST_LAST)])
    nys = rows[rows["status"] == "NOT YET SUBMITTED"].groupby("game_id").size()
    print(f"report found before tip for {covers['report'].notna().mean():.1%} of games; "
          f"{len(nys)} games had a team not yet submitted at that time")

    folds, coefs, all_weights, listed = [], [], {}, []
    for year in range(TEST_FIRST, TEST_LAST + 1):
        test_season = season_label(year)
        elo_train = seasons(ELO_FIRST + 1, year - 1)
        inj_train = seasons(INJ_FIRST, year - 1)

        in_elo = base["season"].isin(elo_train).to_numpy()
        y_elo = base.loc[in_elo, "home_win"].to_numpy()
        best = min(runs, key=lambda p: log_loss(y_elo, runs[p][0][in_elo]))
        frame = base.copy()
        frame["p_elo"], frame["elo_diff"] = runs[best]

        weights = status_weights(rows[rows["season"].isin(inj_train)], logs)
        all_weights[test_season] = weights
        frame = frame.merge(game_features(frame, rows, weights), on="game_id", how="left")

        # Who each test game was missing, with this fold's status weights (for the web page).
        tr = rows[(rows["season"] == test_season) & (rows["status"] != "NOT YET SUBMITTED")].copy()
        tr["p_sit"] = tr["status"].map(weights).fillna(0.0)
        tr["missing"] = tr["p_sit"] * tr["value"]
        listed.append(tr)

        train = frame[frame["season"].isin(inj_train)]
        test = frame[frame["season"] == test_season].copy()
        for name, cols in VARIANTS.items():
            model = fit(train, cols)
            test[name] = model.predict_proba(design(test, cols))[:, 1]
            if cols:
                coefs.append({"test season": test_season, "feature": cols[0], "coef": model.coef_[0][-1]})
        market, _, _ = build_season(test_season)
        test = test.merge(market[["game_id", "p_home_market"]], on="game_id", how="left", validate="one_to_one")
        folds.append(test)

    preds = pd.concat(folds, ignore_index=True)
    pd.set_option("display.width", 200)

    print("\n=== status weights: share of listed players (with a recent contribution) who sat ===")
    print(pd.DataFrame(all_weights).reindex(STATUS_ORDER).round(3).to_string())

    rows_out = []
    for season, g in preds.groupby("season"):
        r = {"season": season, "games": len(g)}
        r.update({name: log_loss(g["home_win"], g[name]) for name in VARIANTS})
        r["market"] = log_loss(g["home_win"], g["p_home_market"])
        rows_out.append(r)
    table = pd.DataFrame(rows_out)
    print("\n=== log loss by test season (lower is better) ===")
    print(table.round(4).to_string(index=False))

    y = preds["home_win"]
    print(f"\n=== pooled, {len(preds)} games ===")
    for name in VARIANTS:
        print(f"  {name:<14} {log_loss(y, preds[name]):.4f}")
    print(f"  {'market':<14} {log_loss(y, preds['p_home_market']):.4f}")
    for name in ("+inj value", "+inj minutes"):
        d, se = paired(y, preds["base"], preds[name])
        wins = sum(r[name] < r["base"] for r in rows_out)
        print(f"\n{name}: improves log loss by {d:+.4f} per game (95% CI {d - 1.96 * se:+.4f} to {d + 1.96 * se:+.4f}); "
              f"better than base in {wins}/{len(rows_out)} seasons")
    gap_base = log_loss(y, preds["base"]) - log_loss(y, preds["p_home_market"])
    gap_inj = log_loss(y, preds["+inj value"]) - log_loss(y, preds["p_home_market"])
    print(f"gap to market: {gap_base:.4f} without injuries, {gap_inj:.4f} with ({1 - gap_inj / gap_base:.0%} closed)")

    print("\n=== injury coefficient by fold ===")
    print(pd.DataFrame(coefs).pivot(index="test season", columns="feature", values="coef").round(3).to_string())

    out = PROCESSED_DIR / "injury_predictions.csv"
    keep = ["game_id", "season", "date", "home", "away", "home_win", "home_missing_value", "away_missing_value",
            "home_missing_minutes", "away_missing_minutes", "inj_value", "inj_minutes", *VARIANTS, "p_home_market"]
    preds[keep].rename(columns=OUTPUT_NAMES).to_csv(out, index=False, date_format="%Y-%m-%d")

    names = logs.drop_duplicates("player_id", keep="last").set_index("player_id")["player_name"]
    players_out = pd.concat(listed, ignore_index=True)
    players_out["name"] = players_out["player_id"].map(names).fillna(players_out["player"])
    players_out = players_out[["game_id", "team_code", "name", "status", "value", "p_sit", "missing"]]
    players_out.to_csv(PROCESSED_DIR / "injury_players.csv", index=False)
    print(f"\nwrote {out.name}, injury_players.csv to data/processed/")


if __name__ == "__main__":
    main()
