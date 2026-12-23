"""Player box scores, and how much each player has recently given his team.

A player's *contribution* entering a game is his average Game Score over his team's
previous WINDOW games, counting 0 for games he missed. Only earlier games count,
so it is known before tip-off. A player who has been out for weeks has little
contribution left to lose: the team's recent results (and its Elo) already
reflect playing without him.
"""

import re
import time

import numpy as np
import pandas as pd

from nbabet import RAW_DIR
from nbabet.injuries import squash
from nbabet.teams import to_franchise

WINDOW = 20
LOG_COLUMNS = ["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GAME_ID", "GAME_DATE", "MIN",
               "PTS", "FGM", "FGA", "FTM", "FTA", "OREB", "DREB", "AST", "STL", "BLK", "TOV", "PF", "PLUS_MINUS"]


def fetch_player_logs(season: str, retries: int = 3) -> pd.DataFrame:
    """Every player's regular-season box score lines for a season (cached)."""
    path = RAW_DIR / f"player_logs_{season}.csv"
    if not path.exists():
        from nba_api.stats.endpoints import playergamelogs

        for attempt in range(1, retries + 1):
            try:
                raw = playergamelogs.PlayerGameLogs(season_nullable=season, season_type_nullable="Regular Season",
                                                    league_id_nullable="00", timeout=60).get_data_frames()[0]
                break
            except Exception as exc:
                if attempt == retries:
                    raise
                print(f"nba_api attempt {attempt} failed ({exc!r}); retrying")
                time.sleep(5 * attempt)
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        raw[LOG_COLUMNS].to_csv(path, index=False)
    df = pd.read_csv(path, dtype={"GAME_ID": str})
    out = pd.DataFrame({
        "player_id": df["PLAYER_ID"],
        "player_name": df["PLAYER_NAME"],
        "team": df["TEAM_ABBREVIATION"].map(to_franchise),
        "game_id": df["GAME_ID"],
        "minutes": df["MIN"].astype(float),
        "gmsc": game_score(df),
    })
    out.insert(0, "season", season)
    return out


def game_score(df: pd.DataFrame) -> pd.Series:
    """John Hollinger's Game Score: a box-score summary on roughly a points scale."""
    return (df["PTS"] + 0.4 * df["FGM"] - 0.7 * df["FGA"] - 0.4 * (df["FTA"] - df["FTM"])
            + 0.7 * df["OREB"] + 0.3 * df["DREB"] + df["STL"] + 0.7 * df["AST"] + 0.7 * df["BLK"]
            - 0.4 * df["PF"] - df["TOV"])


SUFFIX = re.compile(r"(?:Jr|Sr|II|III|IV|V)\.?$")


def name_keys(full_name: str) -> set[str]:
    """Report names are "Last, First" with spaces sometimes dropped. Return every
    squashed last+first ordering of a "First Last" name, one per split point, so
    "Wendell Carter Jr." gives "carterjrwendell" (and "jrwendellcarter")."""
    parts = full_name.split()
    return {squash("".join(parts[i:]) + "".join(parts[:i])) for i in range(1, len(parts))} or {squash(full_name)}


def bare_name_keys(full_name: str) -> set[str]:
    """name_keys without a generational suffix ("Jimmy Butler III" -> "butlerjimmy")."""
    parts = full_name.split()
    if len(parts) > 2 and SUFFIX.fullmatch(parts[-1]):
        return name_keys(" ".join(parts[:-1]))
    return name_keys(full_name)


def bare_report_key(player: str) -> str:
    """Report name "Butler III, Jimmy" or "CarterJr.,Wendell" -> key without the suffix."""
    last, _, first = str(player).partition(",")
    return squash(SUFFIX.sub("", last.strip()) + first)


def team_games(games: pd.DataFrame) -> pd.DataFrame:
    """One row per team per game, in date order."""
    long = pd.concat([
        games[["game_id", "date", "home"]].rename(columns={"home": "team"}),
        games[["game_id", "date", "away"]].rename(columns={"away": "team"}),
    ])
    return long.sort_values(["team", "date", "game_id"]).reset_index(drop=True)


def contributions(logs: pd.DataFrame, games: pd.DataFrame, window: int = WINDOW) -> pd.DataFrame:
    """Each player's contribution to his team entering each of the team's games:
    mean Game Score (and minutes) over the team's previous `window` games, 0 when
    absent. Rows only where the player has a nonzero contribution."""
    out = []
    for team, sched in team_games(games).groupby("team", sort=False):
        mine = logs[logs["team"] == team]
        if mine.empty:
            continue
        order = sched["game_id"].tolist()
        cols = {}
        for col, name in (("gmsc", "value"), ("minutes", "minutes")):
            wide = (mine.pivot_table(index="game_id", columns="player_id", values=col, aggfunc="sum")
                    .reindex(order).fillna(0.0))
            # shift(1): a game's own box score is never part of its contribution
            cols[name] = wide.rolling(window, min_periods=1).mean().shift(1).stack()
        frame = pd.DataFrame(cols)
        frame = frame.dropna()
        frame = frame[(frame["value"] != 0) | (frame["minutes"] != 0)].reset_index()
        frame.columns = ["game_id", "player_id", "value", "minutes"]
        frame["team"] = team
        out.append(frame)
    return pd.concat(out, ignore_index=True)[["game_id", "team", "player_id", "value", "minutes"]]


def player_ids_by_key(logs: pd.DataFrame, keys_of=name_keys) -> pd.DataFrame:
    """(team, name key) -> player_id, from every name a team's players appeared under."""
    pairs = logs[["team", "player_id", "player_name"]].drop_duplicates()
    rows = [(t, k, pid) for t, pid, name in pairs.itertuples(index=False) for k in keys_of(name)]
    keys = pd.DataFrame(rows, columns=["team", "player_key", "player_id"]).drop_duplicates()
    # A key that points at two different players on one team is ambiguous: drop it.
    dup = keys.duplicated(["team", "player_key"], keep=False)
    return keys[~dup]


def match_report_players(inj: pd.DataFrame, logs: pd.DataFrame) -> pd.DataFrame:
    """Add player_id to injury-report rows (NaN when the name matches no one who has
    played for that team: usually two-way and G League players). Exact names first;
    then both sides without a suffix, since one source sometimes drops "III" or "Jr."."""
    exact = player_ids_by_key(logs).rename(columns={"team": "team_code"})
    out = inj.merge(exact, on=["team_code", "player_key"], how="left")
    bare = player_ids_by_key(logs, bare_name_keys).rename(columns={"team": "team_code", "player_key": "bare_key",
                                                                   "player_id": "bare_id"})
    out["bare_key"] = out["player"].map(bare_report_key)
    out = out.merge(bare, on=["team_code", "bare_key"], how="left")
    out["player_id"] = out["player_id"].fillna(out["bare_id"])
    # Last resort for nicknames ("Claxton, Nicolas" vs "Nic Claxton"): the last name,
    # if exactly one player who has played for that team carries it.
    surnames = player_ids_by_key(logs, lambda n: {surname(n)}).rename(
        columns={"team": "team_code", "player_key": "surname", "player_id": "surname_id"})
    out["surname"] = out["player"].map(lambda p: surname(str(p).partition(",")[0]))
    out = out.merge(surnames, on=["team_code", "surname"], how="left")
    out["player_id"] = out["player_id"].fillna(out["surname_id"])
    return out.drop(columns=["bare_key", "bare_id", "surname", "surname_id"])


def surname(name: str) -> str:
    """Final word of a name, without a suffix: "Lonnie Walker IV" and "Walker IV" -> "walker".
    Newer reports drop spaces ("CarterJr."), so the suffix is stripped before splitting."""
    words = SUFFIX.sub("", name.strip()).split()
    return squash(words[-1]) if words else ""


def played(logs: pd.DataFrame) -> pd.Series:
    """Set-like index of (game_id, player_id) pairs where the player got minutes."""
    p = logs[logs["minutes"] > 0]
    return pd.MultiIndex.from_frame(p[["game_id", "player_id"]])


STATUS_ORDER = ["Out", "Doubtful", "Questionable", "Probable", "Available"]


def status_weights(rows: pd.DataFrame, logs: pd.DataFrame) -> pd.Series:
    """P(player sits | listed status), from matched rows with a real contribution."""
    r = rows[rows["player_id"].notna() & (rows["value"] > 0)]
    idx = pd.MultiIndex.from_arrays([r["game_id"], r["player_id"].astype(int)])
    sat = ~idx.isin(played(logs))
    return pd.Series(sat, index=r.index).groupby(r["status"]).mean().reindex(STATUS_ORDER).fillna(0.0)


def missing_value(rows: pd.DataFrame, weights: pd.Series, col: str = "value") -> pd.DataFrame:
    """Per game and team: sum of status weight x contribution of listed players."""
    w = rows["status"].map(weights).fillna(0.0)
    return (rows.assign(m=w * rows[col]).groupby(["game_id", "team_code"])["m"].sum()
            .rename(f"missing_{col}").reset_index())


def attach_contributions(rows: pd.DataFrame, contrib: pd.DataFrame) -> pd.DataFrame:
    """Add value/minutes contributions (0 when unmatched or no recent minutes)."""
    r = rows.copy()
    r["player_id"] = r["player_id"].astype("Int64")
    c = contrib.rename(columns={"team": "team_code"})
    c["player_id"] = c["player_id"].astype("Int64")
    r = r.merge(c, on=["game_id", "team_code", "player_id"], how="left")
    r[["value", "minutes"]] = r[["value", "minutes"]].fillna(0.0)
    return r
