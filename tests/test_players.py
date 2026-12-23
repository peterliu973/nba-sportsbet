import pandas as pd

from nbabet.injuries import squash
from nbabet.players import contributions, match_report_players, missing_value, name_keys, status_weights


def test_name_keys_match_report_spellings():
    keys = name_keys("Wendell Carter Jr.")
    assert squash("CarterJr.,Wendell") in keys
    assert squash("Carter Jr., Wendell") in keys
    assert squash("Jokić, Nikola") in name_keys("Nikola Jokic")


def games3():
    return pd.DataFrame({"game_id": ["g1", "g2", "g3"],
                         "date": pd.to_datetime(["2024-01-01", "2024-01-03", "2024-01-05"]),
                         "home": ["AAA", "BBB", "AAA"], "away": ["BBB", "AAA", "BBB"]})


def logs(rows):
    return pd.DataFrame(rows, columns=["player_id", "player_name", "team", "game_id", "minutes", "gmsc"])


def test_contribution_uses_only_earlier_games():
    lg = logs([(1, "A One", "AAA", "g1", 30, 10.0), (1, "A One", "AAA", "g2", 34, 20.0),
               (2, "A Two", "AAA", "g3", 40, 30.0)])
    c = contributions(lg, games3()).set_index(["game_id", "player_id"])
    assert (("g1", 1) not in c.index)                     # nothing before the first game
    assert c.loc[("g2", 1), "value"] == 10.0              # g2's own 20 is not included
    assert c.loc[("g3", 1), "value"] == 15.0              # mean of g1, g2
    assert c.loc[("g3", 1), "minutes"] == 32.0
    assert ("g3", 2) not in c.index                       # his only game is g3 itself


def test_absences_dilute_contribution():
    lg = logs([(1, "A One", "AAA", "g1", 30, 12.0)])      # plays g1, then sits g2
    c = contributions(lg, games3()).set_index(["game_id", "player_id"])
    assert c.loc[("g3", 1), "value"] == 6.0               # (12 + 0) / 2


def test_status_weights_and_missing_value():
    lg = logs([(1, "A One", "AAA", "g3", 30, 10.0)])      # player 1 played g3, player 2 didn't
    rows = pd.DataFrame({"game_id": ["g3", "g3"], "team_code": ["AAA", "AAA"], "player_id": [1, 2],
                         "status": ["Questionable", "Questionable"], "value": [8.0, 4.0], "minutes": [30.0, 20.0]})
    wts = status_weights(rows, lg)
    assert wts["Questionable"] == 0.5 and wts["Out"] == 0.0
    mv = missing_value(rows, wts)
    assert mv["missing_value"].tolist() == [6.0]          # 0.5 * (8 + 4)


def test_suffix_dropped_on_one_side():
    lg = logs([(7, "Jimmy Butler III", "MIA", "g1", 34, 20.0), (8, "Wendell Carter Jr.", "ORL", "g1", 30, 12.0)])
    inj = pd.DataFrame({"team_code": ["MIA", "MIA", "ORL"], "player": ["Butler, Jimmy", "Nobody, Some", "Carter Jr., Wendell"]})
    inj["player_key"] = inj["player"].map(squash)
    assert match_report_players(inj, lg)["player_id"].tolist()[0] == 7
    out = match_report_players(inj, lg)
    assert pd.isna(out["player_id"].iloc[1]) and out["player_id"].iloc[2] == 8


def test_nickname_falls_back_to_unique_surname():
    lg = logs([(9, "Nic Claxton", "BKN", "g1", 30, 12.0), (10, "Jrue Holiday", "BOS", "g1", 30, 12.0),
               (11, "Aaron Holiday", "BOS", "g1", 10, 3.0)])
    inj = pd.DataFrame({"team_code": ["BKN", "BOS"], "player": ["Claxton, Nicolas", "Holiday, J."]})
    inj["player_key"] = inj["player"].map(squash)
    out = match_report_players(inj, lg)
    assert out["player_id"].iloc[0] == 9
    assert pd.isna(out["player_id"].iloc[1])          # two Holidays on one team: don't guess
