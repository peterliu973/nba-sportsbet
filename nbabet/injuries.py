"""Official NBA injury reports: download, parse, and pick the last report before tip-off.

The league publishes a PDF several times a day (three a day through 2020-21, hourly
after that) at

    https://ak-static.cms.nba.com/referee/injury/Injury-Report_<YYYY-MM-DD>_<HH><AM|PM>.pdf

Each report lists, per game: game date and time (ET), matchup, team, player
("Last, First"), current status (Out / Doubtful / Questionable / Probable / Available)
and a reason. Reports exist from January 2019 on.

No leakage: a game only ever uses a report whose own timestamp (printed in its
header) is at least LEAD before tip-off.

    python -m nbabet.injuries --season 2024-25
"""

import argparse
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from nbabet import PROCESSED_DIR, RAW_DIR

URL = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_{date}_{hour}.pdf"
REPORT_DIR = RAW_DIR / "injury_reports"
SCHEDULE_DIR = RAW_DIR / "schedule"
# The CDN refuses requests without a browser user agent.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
LEAD = pd.Timedelta(minutes=30)        # report must be stamped at least this long before tip
FIRST_SEASON = "2019-20"               # first full season with reports
STATUSES = ["Out", "Doubtful", "Questionable", "Probable", "Available"]

HEADER_KEYS = {
    "gamedate": "game_date", "gametime": "game_time", "matchup": "matchup", "team": "team",
    "playername": "player", "category": "category", "reason": "reason",
    "currentstatus": "status", "previousstatus": "prev_status",
}
CARRY = ["game_date", "game_time", "matchup", "team"]  # blank cells repeat the row above


# ---------- text helpers ----------

def squash(text: str) -> str:
    """Lowercase letters and digits only, accents removed. Newer reports drop the
    spaces inside names ("CarterJr.,Wendell"), so all matching uses this form."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", text.lower())


def hour_label(hour: int) -> str:
    """0 -> '12AM', 13 -> '01PM' (the file-name form)."""
    return f"{(hour % 12) or 12:02d}{'AM' if hour < 12 else 'PM'}"


def parse_game_time(date: pd.Timestamp, text: str) -> pd.Timestamp:
    """'07:30 (ET)' on a game date -> Eastern timestamp. NBA games tip between noon
    and 11 PM, so 12 is noon and 1..11 are PM."""
    m = re.match(r"(\d{1,2}):(\d{2})", text)
    if not m:
        raise ValueError(f"bad game time {text!r}")
    hour, minute = int(m.group(1)), int(m.group(2))
    hour = 12 if hour == 12 else hour + 12
    return date.normalize() + pd.Timedelta(hours=hour, minutes=minute)


def team_codes() -> dict[str, str]:
    """Squashed full team name -> tricode."""
    from nba_api.stats.static import teams

    out = {squash(t["full_name"]): t["abbreviation"] for t in teams.get_teams()}
    out[squash("LA Clippers")] = "LAC"
    return out


def resolve_team(cell: str, away: str, home: str, codes: dict[str, str]) -> str:
    """Which of the matchup's two teams a team cell names. Older reports wrap long
    names over two lines ("Minnesota" / "Timberwolves"), so a fragment is enough
    as long as it fits only one of the two teams."""
    frag = squash(cell)
    hits = {code for name, code in codes.items() if code in (away, home) and frag and frag in name}
    if len(hits) != 1:
        raise ValueError(f"team cell {cell!r} doesn't identify one team of {away}@{home}")
    return hits.pop()


# ---------- parsing ----------

@dataclass
class Report:
    time: pd.Timestamp       # timestamp printed in the header (ET)
    rows: pd.DataFrame       # one row per listed player, plus not-submitted team rows


def _lines(words: list[dict], tol: float = 2.0) -> list[list[dict]]:
    """Group words into visual lines by their top coordinate."""
    lines: list[list[dict]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if lines and abs(lines[-1][0]["top"] - w["top"]) <= tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(line, key=lambda w: w["x0"]) for line in lines]


def _header_columns(line: list[dict], gap: float = 6.0) -> list[tuple[float, str]] | None:
    """Column start positions from the header line, or None if this isn't one."""
    labels: list[list[dict]] = []
    for w in line:
        if labels and w["x0"] - labels[-1][-1]["x1"] < gap:
            labels[-1].append(w)
        else:
            labels.append([w])
    cols = []
    for label in labels:
        key = HEADER_KEYS.get(squash("".join(w["text"] for w in label)))
        if key:
            cols.append((label[0]["x0"] - 3.0, key))
    keys = {k for _, k in cols}
    return cols if {"matchup", "player", "status"} <= keys else None


def _cells(line: list[dict], cols: list[tuple[float, str]]) -> dict[str, str]:
    cells: dict[str, list[str]] = {}
    for w in line:
        key = None
        for start, k in cols:
            if w["x0"] >= start:
                key = k
        if key:
            cells.setdefault(key, []).append(w["text"])
    return {k: " ".join(v) for k, v in cells.items()}


def parse_words(pages: list[list[dict]]) -> Report:
    """Parse a report from pdfplumber word boxes (one list per page)."""
    stamp = None
    cols = None
    carry: dict[str, str] = {}
    rows: list[dict] = []
    for page_no, words in enumerate(pages):
        lines = _lines(words)
        page_rows: list[dict] = []
        name_parts: list[tuple[float, str]] = []     # (top, text), joined in top order
        reason_parts: list[tuple[float, str]] = []
        for line in lines:
            text = " ".join(w["text"] for w in line)
            flat = squash(text)
            if flat.startswith("injuryreport"):
                m = re.search(r"(\d{2}/\d{2}/\d{2})\s*(\d{2}:\d{2})\s*([AP]M)", text)
                if m and stamp is None:
                    stamp = pd.to_datetime(" ".join(m.groups()), format="%m/%d/%y %I:%M %p")
                continue
            if re.fullmatch(r"page\d+of\d+", flat):
                continue
            header = _header_columns(line)
            if header:
                cols = header
                continue
            if cols is None:
                continue
            cells = _cells(line, cols)
            for k in CARRY:
                if cells.get(k):
                    carry[k] = cells[k]
            top = line[0]["top"]
            reason = " ".join(cells.get(k, "") for k in ("category", "reason")).strip()
            # Every player has exactly one status, so the status cell anchors a row.
            # Names and reasons can wrap onto lines just above or below it.
            if cells.get("status"):
                page_rows.append({**{k: carry.get(k) for k in CARRY}, "player": "",
                                  "status": cells["status"], "reason": "", "top": top, "page": page_no})
                if cells.get("player"):
                    name_parts.append((top, cells["player"]))
                if reason:
                    reason_parts.append((top, reason))
            elif "notyetsubmitted" in flat:
                rows.append({**{k: carry.get(k) for k in CARRY}, "player": None,
                             "status": "NOT YET SUBMITTED", "reason": "", "top": top, "page": page_no})
            else:
                if cells.get("player"):
                    name_parts.append((top, cells["player"]))
                if reason:
                    reason_parts.append((top, reason))
        for parts, field in ((name_parts, "player"), (reason_parts, "reason")):
            for top, text in sorted(parts):
                if not page_rows:
                    break
                near = min(page_rows, key=lambda r: abs(r["top"] - top))
                near[field] = f"{near[field]} {text}".strip()
        rows.extend(page_rows)
    if stamp is None:
        raise ValueError("report has no 'Injury Report: <date> <time>' header")
    df = pd.DataFrame(rows, columns=CARRY + ["player", "status", "reason", "top", "page"])
    return Report(time=stamp, rows=df.drop(columns=["top", "page"]))


def parse_report(path: Path) -> Report:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        pages = [p.extract_words() for p in pdf.pages]
    return parse_words(pages)


def tidy_rows(report: Report, codes: dict[str, str]) -> pd.DataFrame:
    """Typed rows: date, tip time, away/home tricodes, team tricode, squashed player key."""
    df = report.rows.dropna(subset=["game_date", "matchup", "team"]).copy()
    if df.empty:
        return df.assign(tip=pd.NaT, away="", home="", team_code="", player_key="")
    df["game_date"] = pd.to_datetime(df["game_date"], format="%m/%d/%Y")
    df["tip"] = [parse_game_time(d, t) for d, t in zip(df["game_date"], df["game_time"])]
    teams = df["matchup"].str.replace(" ", "").str.split("@", expand=True)
    df["away"], df["home"] = teams[0], teams[1]
    # All-Star weekend lists exhibition games ("UNK@UNK", "Non-NBA Team"): not ours.
    nba = set(codes.values())
    df = df[df["away"].isin(nba) & df["home"].isin(nba)].copy()
    df["team_code"] = [resolve_team(t, a, h, codes) for t, a, h in zip(df["team"], df["away"], df["home"])]
    df["player_key"] = df["player"].fillna("").map(squash)
    df["status"] = df["status"].str.strip()
    known = df["status"].isin(STATUSES + ["NOT YET SUBMITTED"])
    if not known.all():
        raise ValueError(f"unknown statuses: {df.loc[~known, 'status'].unique().tolist()}")
    df["report_time"] = report.time
    return df.drop(columns=["game_time", "matchup", "team"])


# ---------- downloading ----------

class Fetcher:
    """Downloads reports once; remembers which ones don't exist."""

    def __init__(self, folder: Path = REPORT_DIR, pause: float = 0.25):
        import requests

        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.pause = pause
        self.downloads = 0

    def get(self, date: pd.Timestamp, hour: int) -> Path | None:
        name = f"Injury-Report_{date:%Y-%m-%d}_{hour_label(hour)}"
        pdf, missing = self.folder / f"{name}.pdf", self.folder / f"{name}.missing"
        if pdf.exists():
            return pdf
        if missing.exists():
            return None
        url = URL.format(date=f"{date:%Y-%m-%d}", hour=hour_label(hour))
        for attempt in range(3):
            try:
                resp = self.session.get(url, timeout=30)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        time.sleep(self.pause)
        self.downloads += 1
        if resp.status_code == 200 and resp.content[:4] == b"%PDF":
            pdf.write_bytes(resp.content)
            return pdf
        if resp.status_code in (403, 404):
            missing.touch()
            return None
        raise RuntimeError(f"{url}: HTTP {resp.status_code}")


# ---------- schedule (tip times) ----------

def fetch_schedule(season: str) -> pd.DataFrame:
    """game_id -> Eastern tip time, cached."""
    path = SCHEDULE_DIR / f"schedule_{season}.csv"
    if not path.exists():
        from nba_api.stats.endpoints import scheduleleaguev2

        raw = scheduleleaguev2.ScheduleLeagueV2(season=season, league_id="00", timeout=60).get_data_frames()[0]
        SCHEDULE_DIR.mkdir(parents=True, exist_ok=True)
        raw[["gameId", "gameDateTimeEst", "homeTeam_teamTricode", "awayTeam_teamTricode"]].to_csv(path, index=False)
    df = pd.read_csv(path, dtype={"gameId": str})
    return pd.DataFrame({
        "game_id": df["gameId"],
        "tip": pd.to_datetime(df["gameDateTimeEst"].str.slice(0, 19)),
    })


# ---------- per-game report selection ----------

def reports_for_games(games: pd.DataFrame, fetcher: Fetcher, codes: dict[str, str],
                      log_every: int = 50) -> tuple[pd.DataFrame, pd.DataFrame]:
    """For each game (needs game_id, date, home, away, tip), find the last report
    stamped at least LEAD before tip-off and return:
      rows  - that report's lines for the game (players, or NOT YET SUBMITTED teams)
      cover - one row per game: report file, report time, whether the game was listed
    """
    parsed: dict[Path, pd.DataFrame | None] = {}
    stamps: dict[Path, pd.Timestamp] = {}

    def load(path: Path):
        if path not in parsed:
            rep = parse_report(path)
            stamps[path] = rep.time
            parsed[path] = tidy_rows(rep, codes)
        return parsed[path]

    out_rows, cover = [], []
    days = games.sort_values("tip").groupby(games["date"].dt.normalize())
    for i, (day, day_games) in enumerate(days):
        for g in day_games.itertuples(index=False):
            cutoff = g.tip - LEAD
            chosen = None
            # Same-day reports only: an earlier day's report doesn't list today's games reliably.
            for hour in range(min(cutoff.hour, 23), -1, -1):
                if cutoff.normalize() != day.normalize():
                    break
                path = fetcher.get(day, hour)
                if path is None:
                    continue
                load(path)
                if stamps[path] <= cutoff:
                    chosen = path
                    break
            if chosen is None:
                cover.append({"game_id": g.game_id, "report": None, "report_time": pd.NaT, "listed": False})
                continue
            rows = parsed[chosen]
            mine = rows[(rows["game_date"] == day) & (rows["home"] == g.home) & (rows["away"] == g.away)]
            cover.append({"game_id": g.game_id, "report": chosen.name, "report_time": stamps[chosen],
                          "listed": len(mine) > 0})
            if len(mine):
                out_rows.append(mine.assign(game_id=g.game_id))
        if log_every and (i + 1) % log_every == 0:
            print(f"  {day:%Y-%m-%d}: {i + 1} days, {fetcher.downloads} requests so far", flush=True)
    rows = pd.concat(out_rows, ignore_index=True) if out_rows else pd.DataFrame()
    return rows, pd.DataFrame(cover)


def build_injuries(season: str, fetcher: Fetcher | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    from nbabet.games import fetch_games

    games = fetch_games(season)
    games = games.merge(fetch_schedule(season), on="game_id", how="left", validate="one_to_one")
    if games["tip"].isna().any():
        raise ValueError(f"{season}: {games['tip'].isna().sum()} games without a tip time")
    fetcher = fetcher or Fetcher()
    rows, cover = reports_for_games(games, fetcher, team_codes())
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    rows.to_csv(PROCESSED_DIR / f"injuries_{season}.csv", index=False)
    cover.to_csv(PROCESSED_DIR / f"injury_cover_{season}.csv", index=False)
    return rows, cover


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--season", action="append", required=True, help="e.g. 2024-25; repeat for several")
    args = ap.parse_args(argv)
    fetcher = Fetcher()
    for season in args.season:
        print(f"{season}: finding the last report before each tip-off", flush=True)
        rows, cover = build_injuries(season, fetcher)
        n = len(cover)
        has = cover["report"].notna()
        print(f"{season}: {n} games; report found for {has.sum()} ({has.mean():.1%}), "
              f"game listed in it for {cover['listed'].sum()} ({cover['listed'].mean():.1%}); "
              f"{(rows['status'] != 'NOT YET SUBMITTED').sum() if len(rows) else 0} player lines; "
              f"{(rows['status'] == 'NOT YET SUBMITTED').sum() if len(rows) else 0} teams not yet submitted", flush=True)


if __name__ == "__main__":
    main()
