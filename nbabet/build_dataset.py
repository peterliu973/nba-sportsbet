"""Join one season of nba_api games to Kaggle betting lines and report the match.

    python -m nbabet.build_dataset --season 2024-25
"""

import argparse
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from nbabet import PROCESSED_DIR
from nbabet.games import fetch_games
from nbabet.market import brier, fit_spread_model, log_loss, no_vig_home_prob
from nbabet.odds import download_odds, load_odds, read_odds_csv, season_end_year

KEY = ["date", "home", "away"]
ODDS_COLS = ["odds_home_pts", "odds_away_pts", "home_spread", "total", "ml_home", "ml_away"]


@dataclass
class MatchReport:
    n_games: int
    n_odds: int
    exact: int = 0
    fuzzy: int = 0
    unmatched_games: pd.DataFrame = field(default_factory=pd.DataFrame)
    unused_odds: pd.DataFrame = field(default_factory=pd.DataFrame)
    score_conflicts: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def match_rate(self) -> float:
        return (self.exact + self.fuzzy) / self.n_games if self.n_games else 0.0


def join_games_odds(games: pd.DataFrame, odds: pd.DataFrame, max_day_shift: int = 1):
    """Left-join games to odds on (date, home, away), then match leftovers on
    (home, away) within +/- max_day_shift days. Each odds row is used once."""
    dupes = odds[odds.duplicated(KEY, keep=False)]
    if not dupes.empty:
        raise ValueError(f"Duplicate odds rows for the same game:\n{dupes[KEY]}")

    odds = odds.reset_index(drop=True).assign(_odds_idx=lambda d: d.index)
    merged = games.merge(odds[KEY + ODDS_COLS + ["_odds_idx"]], on=KEY, how="left")
    merged["match_type"] = np.where(merged["_odds_idx"].notna(), "exact", None)
    used = set(merged["_odds_idx"].dropna().astype(int))

    for i in merged.index[merged["match_type"].isna()]:
        g = merged.loc[i]
        cand = odds[(odds["home"] == g["home"]) & (odds["away"] == g["away"])
                    & ~odds["_odds_idx"].isin(used)]
        cand = cand[(cand["date"] - g["date"]).abs() <= pd.Timedelta(days=max_day_shift)]
        if len(cand) == 1:
            row = cand.iloc[0]
            merged.loc[i, ODDS_COLS + ["_odds_idx"]] = row[ODDS_COLS + ["_odds_idx"]].values
            merged.loc[i, "match_type"] = "fuzzy"
            used.add(int(row["_odds_idx"]))

    matched = merged["match_type"].notna()
    conflict = matched & ((merged["home_pts"] != merged["odds_home_pts"])
                          | (merged["away_pts"] != merged["odds_away_pts"]))
    report = MatchReport(
        n_games=len(games),
        n_odds=len(odds),
        exact=int((merged["match_type"] == "exact").sum()),
        fuzzy=int((merged["match_type"] == "fuzzy").sum()),
        unmatched_games=merged.loc[~matched, ["game_id"] + KEY],
        unused_odds=odds.loc[~odds["_odds_idx"].isin(used), KEY],
        score_conflicts=merged.loc[conflict, ["game_id"] + KEY + ["home_pts", "away_pts",
                                                                   "odds_home_pts", "odds_away_pts"]],
    )
    return merged.drop(columns="_odds_idx"), report


def add_market_probs(df: pd.DataFrame, spread_model) -> pd.DataFrame:
    """p_home_market from no-vig moneylines where present, else from the spread."""
    df = df.copy()
    from_ml = no_vig_home_prob(df["ml_home"], df["ml_away"])
    from_spread = spread_model.predict(df["home_spread"])
    has_ml = df["ml_home"].notna() & df["ml_away"].notna()
    df["p_home_spread"] = from_spread  # same method every season, for like-for-like comparison
    df["p_home_market"] = np.where(has_ml, from_ml, from_spread)
    df["p_source"] = np.where(has_ml, "moneyline",
                              np.where(df["home_spread"].notna(), "spread_model", None))
    df.loc[df["p_source"].isna(), "p_home_market"] = np.nan
    return df


def print_report(season: str, report: MatchReport, df: pd.DataFrame, spread_model) -> None:
    print(f"\n=== {season}: games vs. odds ===")
    print(f"games (nba_api)        {report.n_games}")
    print(f"odds rows (Kaggle)     {report.n_odds}")
    print(f"exact matches          {report.exact}")
    print(f"fuzzy (+/-1 day)       {report.fuzzy}")
    print(f"match rate             {report.match_rate:.1%}")
    print(f"unmatched games        {len(report.unmatched_games)}")
    if len(report.unmatched_games):
        print(report.unmatched_games.to_string(index=False))
    print(f"unused odds rows       {len(report.unused_odds)}")
    if len(report.unused_odds):
        print(report.unused_odds.to_string(index=False))
    print(f"score conflicts        {len(report.score_conflicts)}")
    if len(report.score_conflicts):
        print(report.score_conflicts.to_string(index=False))

    print("\n=== market benchmark ===")
    print(f"spread model: logit p = {spread_model.intercept:+.4f} {spread_model.slope:+.4f} * home_spread "
          f"(fit on {spread_model.n_games} games, seasons {spread_model.seasons[0]}-{spread_model.seasons[1]})")
    print(f"p_home_market source   {df['p_source'].value_counts(dropna=False).to_dict()}")
    scored = df.dropna(subset=["p_home_market"])
    print(f"home win rate          {df['home_win'].mean():.3f}")
    print(f"mean p_home_market     {scored['p_home_market'].mean():.3f}")
    print(f"market log loss        {log_loss(scored['home_win'], scored['p_home_market']):.4f}")
    print(f"market Brier           {brier(scored['home_win'], scored['p_home_market']):.4f}")
    print(f"baseline log loss      {log_loss(scored['home_win'], np.full(len(scored), df['home_win'].mean())):.4f}"
          "  (always predict the home win rate)")


def build_season(season: str, refresh: bool = False):
    """Games joined to lines, with market probabilities. Returns (frame, report, spread model)."""
    odds_path = download_odds()
    games = fetch_games(season, refresh=refresh)
    odds = load_odds(season, odds_path)
    merged, report = join_games_odds(games, odds)
    spread_model = fit_spread_model(read_odds_csv(odds_path), before_season=season_end_year(season))
    return add_market_probs(merged, spread_model), report, spread_model


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", default="2024-25")
    ap.add_argument("--refresh", action="store_true", help="re-pull games from nba_api")
    args = ap.parse_args(argv)

    merged, report, spread_model = build_season(args.season, refresh=args.refresh)
    print_report(args.season, report, merged, spread_model)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    out = PROCESSED_DIR / f"games_odds_{args.season}.csv"
    merged.to_csv(out, index=False, date_format="%Y-%m-%d")
    print(f"\nwrote {out.relative_to(PROCESSED_DIR.parent.parent)} ({len(merged)} rows)")


if __name__ == "__main__":
    main()
