"""Elo + logistic-regression baseline, tested on a held-out season.

    python -m nbabet.baseline --test 2024-25

Season roles (nothing from the test season is used for fitting or tuning):
  first season    warm-up only: Elo ratings settle, no scoring
  train seasons   tune Elo (K, home advantage, carryover) and fit the regression
  test season     scored once, next to the betting market
"""

import argparse
import itertools

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from nbabet import PROCESSED_DIR
from nbabet.elo import EloParams, run_elo
from nbabet.features import FEATURES, add_rest, mark_bubble, model_matrix
from nbabet.games import fetch_seasons, season_label
from nbabet.market import brier, log_loss

ELO_GRID = {"k": [10, 15, 20, 25, 30], "home_adv": [0, 25, 50, 75, 100], "carryover": [0.5, 0.75, 0.9]}


def load_history(first: str, test: str) -> pd.DataFrame:
    return add_rest(mark_bubble(fetch_seasons(first, test)))


def tune_elo(games: pd.DataFrame, train_seasons: list[str]) -> tuple[EloParams, pd.DataFrame]:
    """Grid search on train-season log loss of the raw Elo probability."""
    rows = []
    for k, hfa, carry in itertools.product(*ELO_GRID.values()):
        params = EloParams(k=k, home_adv=hfa, carryover=carry)
        rated = run_elo(games, params)
        tr = rated[rated["season"].isin(train_seasons)]
        rows.append({"k": k, "home_adv": hfa, "carryover": carry,
                     "train_log_loss": log_loss(tr["home_win"], tr["p_elo"])})
    grid = pd.DataFrame(rows).sort_values("train_log_loss").reset_index(drop=True)
    best = grid.iloc[0]
    return EloParams(k=float(best.k), home_adv=float(best.home_adv), carryover=float(best.carryover)), grid


def fit_logreg(train: pd.DataFrame) -> LogisticRegression:
    return LogisticRegression(alpha=0.0).fit(model_matrix(train)[FEATURES], train["home_win"])


def scores(y, p) -> dict:
    p = np.asarray(p)
    return {"log_loss": log_loss(y, p), "brier": brier(y, p), "accuracy": float(np.mean((p > 0.5) == y))}


def calibration(y, p, bins=(0, .3, .4, .5, .6, .7, .8, 1)) -> pd.DataFrame:
    df = pd.DataFrame({"y": np.asarray(y), "p": np.asarray(p)})
    df["bucket"] = pd.cut(df["p"], bins)
    return df.groupby("bucket", observed=True).agg(games=("y", "size"), predicted=("p", "mean"),
                                                   actual=("y", "mean")).round(3)


def load_market(test: str) -> pd.DataFrame:
    path = PROCESSED_DIR / f"games_odds_{test}.csv"
    if not path.exists():
        from nbabet.build_dataset import main as build
        build(["--season", test])
    return pd.read_csv(path, dtype={"game_id": str})[["game_id", "home_spread", "p_home_market"]]


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--first", default="2007-08", help="warm-up season (not scored)")
    ap.add_argument("--test", default="2024-25", help="held-out season")
    ap.add_argument("--recent", type=int, default=3, help="seasons in the 'recent' regression window")
    args = ap.parse_args(argv)

    first_year, test_year = int(args.first[:4]), int(args.test[:4])
    train_seasons = [season_label(y) for y in range(first_year + 1, test_year)]
    recent_seasons = train_seasons[-args.recent:]

    games = load_history(args.first, args.test)
    params, grid = tune_elo(games, train_seasons)
    rated = run_elo(games, params)
    train = rated[rated["season"].isin(train_seasons)]
    recent = rated[rated["season"].isin(recent_seasons)]
    test = rated[rated["season"] == args.test].copy()

    print(f"train {train_seasons[0]}..{train_seasons[-1]} ({len(train)} games), "
          f"recent window {recent_seasons[0]}..{recent_seasons[-1]}, test {args.test} ({len(test)} games)")
    print("\n=== Elo tuning (train log loss, top 5) ===")
    print(grid.head(5).to_string(index=False))

    lr_all, lr_recent = fit_logreg(train), fit_logreg(recent)
    for name, m in [("all train seasons", lr_all), ("recent seasons", lr_recent)]:
        coefs = ", ".join(f"{f} {c:+.3f}" for f, c in zip(FEATURES, m.coef_[0]))
        print(f"\nlogreg ({name}): intercept {m.intercept_[0]:+.3f}, {coefs}")

    X_test = model_matrix(test)[FEATURES]
    test["p_lr_all"] = lr_all.predict_proba(X_test)[:, 1]
    test["p_lr_recent"] = lr_recent.predict_proba(X_test)[:, 1]
    test = test.merge(load_market(args.test), on="game_id", how="left")
    if test["p_home_market"].isna().any():
        raise ValueError("Some test games have no market probability")

    y = test["home_win"].to_numpy()
    home_rate = recent["home_win"].mean()  # known before the test season
    results = pd.DataFrame({
        f"home win rate ({home_rate:.3f})": scores(y, np.full(len(y), home_rate)),
        "Elo": scores(y, test["p_elo"]),
        "Elo + logreg (all)": scores(y, test["p_lr_all"]),
        "Elo + logreg (recent)": scores(y, test["p_lr_recent"]),
        "market (spread)": scores(y, test["p_home_market"]),
    }).T
    print(f"\n=== {args.test} held-out results ===")
    print(results.round(4).to_string())

    best = results.drop(index="market (spread)")["log_loss"].idxmin()
    col = {"Elo": "p_elo", "Elo + logreg (all)": "p_lr_all", "Elo + logreg (recent)": "p_lr_recent"}.get(best)
    if col:
        print(f"\n=== calibration: {best} ===")
        print(calibration(y, test[col]).to_string())
    print("\n=== calibration: market ===")
    print(calibration(y, test["p_home_market"]).to_string())

    out = PROCESSED_DIR / f"predictions_{args.test}.csv"
    keep = ["game_id", "date", "home", "away", "home_pts", "away_pts", "home_win", "neutral_site",
            "home_rest", "away_rest", "elo_home", "elo_away", "p_elo", "p_lr_all", "p_lr_recent",
            "home_spread", "p_home_market"]
    test[keep].to_csv(out, index=False, date_format="%Y-%m-%d")
    print(f"\nwrote {out.relative_to(PROCESSED_DIR.parent.parent)}")


if __name__ == "__main__":
    main()
