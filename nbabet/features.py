"""Pre-game features. Everything here is known before tip-off (schedule + past results)."""

import numpy as np
import pandas as pd

# The 2019-20 season restarted in the Orlando bubble: every game from here on was
# at a neutral site, but nba_api still labels a home team with "vs.".
BUBBLE_START = pd.Timestamp("2020-07-30")
MAX_REST = 4  # days off beyond this all look the same (season openers, All-Star break)


def mark_bubble(games: pd.DataFrame) -> pd.DataFrame:
    games = games.copy()
    bubble = (games["season"] == "2019-20") & (games["date"] >= BUBBLE_START)
    games["neutral_site"] = games["neutral_site"] | bubble
    return games


def add_rest(games: pd.DataFrame) -> pd.DataFrame:
    """Days since each team's previous game in the same season, capped at MAX_REST.
    rest = 1 means a back-to-back (played yesterday)."""
    long = pd.concat([
        games[["game_id", "season", "date", "home"]].rename(columns={"home": "team"}).assign(side="home"),
        games[["game_id", "season", "date", "away"]].rename(columns={"away": "team"}).assign(side="away"),
    ]).sort_values(["team", "date"])
    long["rest"] = long.groupby(["season", "team"])["date"].diff().dt.days
    long["rest"] = long["rest"].fillna(MAX_REST).clip(upper=MAX_REST)
    wide = long.pivot(index="game_id", columns="side", values="rest")

    out = games.copy()
    out["home_rest"] = out["game_id"].map(wide["home"]).astype(int)
    out["away_rest"] = out["game_id"].map(wide["away"]).astype(int)
    return out


def model_matrix(df: pd.DataFrame) -> pd.DataFrame:
    """Feature columns for the logistic regression."""
    return pd.DataFrame({
        "elo_diff_100": df["elo_diff"] / 100.0,           # rating gap, no home bonus
        "home_court": (~df["neutral_site"]).astype(float),
        "home_b2b": (df["home_rest"] == 1).astype(float),
        "away_b2b": (df["away_rest"] == 1).astype(float),
        "rest_diff": (df["home_rest"] - df["away_rest"]).astype(float),
    }, index=df.index)


FEATURES = ["elo_diff_100", "home_court", "home_b2b", "away_b2b", "rest_diff"]
