from pathlib import Path

import pandas as pd
import pytest

from nbabet import injuries
from nbabet.injuries import (Report, hour_label, parse_game_time, parse_words, reports_for_games,
                             resolve_team, team_codes, tidy_rows)


def w(text, x0, top, x1=None):
    return {"text": text, "x0": x0, "x1": x1 if x1 is not None else x0 + 4.5 * len(text), "top": top}


def line(top, *cells):
    return [w(text, x0, top) for x0, text in cells]


TITLE = line(11, (314, "Injury"), (361, "Report:"), (422, "02/12/19"), (497, "05:30"), (547, "PM"))

# 2019-style: spaces kept, long team names wrap onto a second line, footer at the bottom.
OLD_PAGE = TITLE + [
    w("Game", 21, 58, 40.6), w("Date", 42.4, 58, 58.2), w("Game", 73.6, 58, 93.2), w("Time", 95, 58, 111.5),
    w("Matchup", 126.3, 58), w("Team", 178.9, 58), w("Player", 269.1, 58, 289.9), w("Name", 291.7, 58, 311.5),
    w("Category", 381.9, 58), w("Reason", 494.7, 58), w("Current", 607.4, 58, 632.7), w("Status", 634.5, 58, 655.3),
    w("Previous", 720.2, 58, 748.9), w("Status", 750.7, 58),
] + line(77, (20, "02/12/2019"), (72.6, "07:30"), (92.8, "(ET)"), (125.3, "LAL@ATL"), (177.9, "Atlanta"),
         (203.4, "Hawks"), (268.1, "Adams,"), (294.1, "Jaylen"), (380.9, "Injury/Illness"), (493.7, "Right"),
         (512.3, "ankle"), (531.6, "sprain"), (606.4, "Out"), (719.2, "Questionable")) \
  + line(113, (72.6, "08:00"), (92.8, "(ET)"), (125.3, "MIN@BOS"), (177.9, "Minnesota"), (268.1, "Smith,"),
         (294.1, "Joe"), (380.9, "G"), (387.7, "League"), (606.4, "Out"), (719.2, "-")) \
  + line(131, (177.9, "Timberwolves"), (268.1, "Doe,"), (290, "John"), (380.9, "Injury/Illness"),
         (606.4, "Questionable"), (719.2, "-")) \
  + line(149, (177.9, "Boston"), (203.4, "Celtics"), (493.7, "NOT"), (510, "YET"), (530, "SUBMITTED")) \
  + line(574, (400, "Page"), (421, "1"), (428, "of"), (436, "1"))

# 2024-style: no spaces, reasons wrap above and below the player's line.
NEW_PAGE = line(45, (289, "Injury"), (355, "Report:"), (438, "11/13/24"), (540, "05:30"), (602, "PM")) + [
    w("GameDate", 23.1, 107.7), w("GameTime", 119.6, 107.7), w("Matchup", 200, 107.7), w("Team", 264.2, 107.7),
    w("PlayerName", 425, 107.7), w("CurrentStatus", 585.7, 107.7), w("Reason", 666.1, 107.7),
] + line(128.9, (667.1, "Injury/Illness-RightAchillesTendon;")) \
  + line(136, (24.1, "11/13/2024"), (120.6, "07:00(ET)"), (201, "IND@ORL"), (265.2, "IndianaPacers"),
         (426, "Jackson,Isaiah"), (586.7, "Out")) \
  + line(143, (667.1, "Tear")) \
  + line(172, (426, "Toppin,Obi"), (586.7, "Questionable"), (667.1, "Injury/Illness-LeftAnkle;Sprain")) \
  + line(200, (24.1, "11/14/2024"), (120.6, "09:00(ET)"), (201, "DAL@UTA"), (265.2, "DallasMavericks"),
         (667.1, "NOTYETSUBMITTED")) \
  + line(538, (399, "Page1of1"))


def test_old_format():
    rep = parse_words([OLD_PAGE])
    assert rep.time == pd.Timestamp("2019-02-12 17:30")
    df = tidy_rows(rep, team_codes())
    players = df[df["status"] != "NOT YET SUBMITTED"]
    assert players[["team_code", "player_key", "status"]].values.tolist() == [
        ["ATL", "adamsjaylen", "Out"], ["MIN", "smithjoe", "Out"], ["MIN", "doejohn", "Questionable"]]
    assert players.iloc[0]["tip"] == pd.Timestamp("2019-02-12 19:30")
    assert players.iloc[0]["reason"] == "Injury/Illness Right ankle sprain"
    nys = df[df["status"] == "NOT YET SUBMITTED"]
    assert nys[["team_code", "away", "home"]].values.tolist() == [["BOS", "MIN", "BOS"]]


def test_wrapped_player_name():
    """Dec 2019 layout: 'Weatherspoon,' above the status line and 'Quinndary' below it."""
    header = [w("Game", 21, 58, 40.6), w("Date", 42.4, 58, 58.2), w("Game", 73.6, 58, 93.2), w("Time", 95, 58, 111.5),
              w("Matchup", 126.3, 58), w("Team", 178.9, 58), w("Player", 269.1, 58, 289.9), w("Name", 291.7, 58, 311.5),
              w("Current", 359.3, 58, 384), w("Status", 386, 58), w("Reason", 434.5, 58),
              w("Previous", 596.2, 58, 625), w("Status", 627, 58)]
    page = TITLE + header + line(401, (20, "12/16/2019"), (72.6, "08:00"), (92.8, "(ET)"), (125.3, "SAS@HOU"),
                                 (177.9, "San"), (193, "Antonio"), (226, "Spurs"), (268.1, "Walker"), (293.1, "IV,"),
                                 (303.4, "Lonnie"), (358.3, "Available"), (595.2, "Questionable")) \
        + line(419, (268.1, "Weatherspoon,")) \
        + line(423, (358.3, "Out"), (433.5, "G"), (440.4, "League"), (465.3, "-"), (469.5, "Two-Way"), (595.2, "-")) \
        + line(427, (268.1, "Quinndary"))
    df = tidy_rows(parse_words([page]), team_codes())
    assert df[["player", "status"]].values.tolist() == [["Walker IV, Lonnie", "Available"],
                                                        ["Weatherspoon, Quinndary", "Out"]]
    assert df.iloc[1]["reason"] == "G League - Two-Way"


def test_new_format_wrapped_reasons():
    df = tidy_rows(parse_words([NEW_PAGE]), team_codes())
    jackson = df[df["player_key"] == "jacksonisaiah"].iloc[0]
    assert jackson["team_code"] == "IND" and jackson["status"] == "Out"
    assert jackson["reason"] == "Injury/Illness-RightAchillesTendon; Tear"
    assert df[df["player_key"] == "toppinobi"].iloc[0]["status"] == "Questionable"
    nys = df[df["status"] == "NOT YET SUBMITTED"].iloc[0]
    assert (nys["team_code"], nys["game_date"], nys["tip"]) == ("DAL", pd.Timestamp("2024-11-14"),
                                                              pd.Timestamp("2024-11-14 21:00"))


def test_resolve_team_fragments():
    codes = team_codes()
    assert resolve_team("Timberwolves", "MIN", "BOS", codes) == "MIN"
    assert resolve_team("LA Clippers", "LAC", "LAL", codes) == "LAC"
    with pytest.raises(ValueError):
        resolve_team("Los Angeles", "LAC", "LAL", codes)   # fits both teams
    with pytest.raises(ValueError):
        resolve_team("Atlanta Hawks", "MIN", "BOS", codes)  # not in this game


def test_times():
    d = pd.Timestamp("2024-01-15")
    assert parse_game_time(d, "12:00 (ET)") == pd.Timestamp("2024-01-15 12:00")
    assert parse_game_time(d, "01:00(ET)") == pd.Timestamp("2024-01-15 13:00")
    assert parse_game_time(d, "10:30 (ET)") == pd.Timestamp("2024-01-15 22:30")
    assert [hour_label(h) for h in (0, 11, 12, 13, 23)] == ["12AM", "11AM", "12PM", "01PM", "11PM"]


class FakeFetcher:
    def __init__(self, hours):
        self.hours = set(hours)
        self.asked = []

    def get(self, date, hour):
        self.asked.append(hour)
        return Path(f"{date:%Y-%m-%d}_{hour:02d}") if hour in self.hours else None


def test_report_choice_never_uses_a_late_report(monkeypatch):
    """Tip 19:30, cutoff 19:00. The 18:00 file is stamped 19:10 (late), so it must be
    skipped for the 17:00 file even though both exist."""
    stamps = {"2024-01-15_17": "17:30", "2024-01-15_18": "19:10", "2024-01-15_19": "19:30"}

    def fake_parse(path):
        rows = pd.DataFrame([{"game_date": "01/15/2024", "game_time": "07:30 (ET)", "matchup": "BOS@NYK",
                              "team": "Boston Celtics", "player": f"Report, {path.name}", "status": "Out",
                              "reason": ""}])
        return Report(time=pd.Timestamp(f"2024-01-15 {stamps[path.name]}"), rows=rows)

    monkeypatch.setattr(injuries, "parse_report", fake_parse)
    games = pd.DataFrame({"game_id": ["g1"], "date": [pd.Timestamp("2024-01-15")], "home": ["NYK"],
                          "away": ["BOS"], "tip": [pd.Timestamp("2024-01-15 19:30")]})
    fetcher = FakeFetcher([17, 18, 19])
    rows, cover = reports_for_games(games, fetcher, team_codes(), log_every=0)
    assert 20 not in fetcher.asked                       # never looks past the cutoff hour
    assert cover.iloc[0]["report_time"] == pd.Timestamp("2024-01-15 17:30")
    assert rows["player"].tolist() == ["Report, 2024-01-15_17"]


def test_no_report_before_tip(monkeypatch):
    monkeypatch.setattr(injuries, "parse_report", lambda p: None)
    games = pd.DataFrame({"game_id": ["g1"], "date": [pd.Timestamp("2024-01-15")], "home": ["NYK"],
                          "away": ["BOS"], "tip": [pd.Timestamp("2024-01-15 12:00")]})
    rows, cover = reports_for_games(games, FakeFetcher([13, 17]), team_codes(), log_every=0)
    assert cover.iloc[0]["report"] is None and not cover.iloc[0]["listed"]
