"""Game results from stats.nba.com via nba_api, one row per game."""

import time
from pathlib import Path

import pandas as pd

from nbabet import RAW_DIR

RAW_COLUMNS = ["GAME_ID", "GAME_DATE", "TEAM_ABBREVIATION", "MATCHUP", "PTS", "WL"]


def _fetch_raw(season: str, retries: int = 3, timeout: int = 30) -> pd.DataFrame:
    from nba_api.stats.endpoints import leaguegamefinder

    for attempt in range(1, retries + 1):
        try:
            finder = leaguegamefinder.LeagueGameFinder(
                season_nullable=season,
                league_id_nullable="00",
                season_type_nullable="Regular Season",
                timeout=timeout,
            )
            return finder.get_data_frames()[0]
        except Exception as exc:  # stats.nba.com stalls or drops connections
            if attempt == retries:
                raise
            wait = 5 * 2 ** (attempt - 1)
            print(f"nba_api attempt {attempt} failed ({exc!r}); retrying in {wait}s")
            time.sleep(wait)


def pivot_games(raw: pd.DataFrame) -> pd.DataFrame:
    """Turn nba_api's one-row-per-team-per-game frame into one row per game.

    MATCHUP is normally "BOS vs. NYK" on the home team's row and "NYK @ BOS" on the
    away team's row. Neutral-site games (international games, NBA Cup knockouts in
    Las Vegas) show "AWAY @ HOME" on *both* rows, so the designated home team is
    parsed from the text rather than inferred from "vs.".
    """
    df = raw[RAW_COLUMNS].copy()
    vs = df["MATCHUP"].str.extract(r"^(\w+) vs\. (\w+)$")
    at = df["MATCHUP"].str.extract(r"^(\w+) @ (\w+)$")
    if (vs[0].isna() & at[0].isna()).any():
        bad = df.loc[vs[0].isna() & at[0].isna(), "MATCHUP"].unique()[:5]
        raise ValueError(f"Unparseable MATCHUP values: {bad}")
    df["home_team"] = vs[0].fillna(at[1])
    df["has_vs"] = vs[0].notna()
    df["is_home"] = df["TEAM_ABBREVIATION"] == df["home_team"]

    per_game = df.groupby("GAME_ID").agg(
        rows=("is_home", "size"), homes=("is_home", "sum"),
        home_names=("home_team", "nunique"), has_vs=("has_vs", "any"),
    )
    broken = per_game[(per_game["rows"] != 2) | (per_game["homes"] != 1) | (per_game["home_names"] != 1)]
    if not broken.empty:
        raise ValueError(f"Games without exactly one home and one away row: {list(broken.index[:5])}")

    home = df[df["is_home"]].set_index("GAME_ID")
    away = df[~df["is_home"]].set_index("GAME_ID")
    games = pd.DataFrame({
        "game_id": home.index,
        "date": pd.to_datetime(home["GAME_DATE"]).dt.normalize().values,
        "home": home["TEAM_ABBREVIATION"].values,
        "away": away.loc[home.index, "TEAM_ABBREVIATION"].values,
        "home_pts": home["PTS"].astype(int).values,
        "away_pts": away.loc[home.index, "PTS"].astype(int).values,
        "neutral_site": (~per_game.loc[home.index, "has_vs"]).values,
    })
    games["home_win"] = (games["home_pts"] > games["away_pts"]).astype(int)
    return games.sort_values(["date", "game_id"]).reset_index(drop=True)


def fetch_games(season: str, refresh: bool = False, cache_dir: Path = RAW_DIR) -> pd.DataFrame:
    """Regular-season games for a season like "2024-25". The raw pull is cached."""
    cache = cache_dir / f"games_{season}.csv"
    if cache.exists() and not refresh:
        raw = pd.read_csv(cache, dtype={"GAME_ID": str})
    else:
        raw = _fetch_raw(season)
        cache.parent.mkdir(parents=True, exist_ok=True)
        raw.to_csv(cache, index=False)
    return pivot_games(raw)
