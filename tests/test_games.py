import pandas as pd
import pytest

from nbabet.games import pivot_games


def raw(rows):
    return pd.DataFrame(rows, columns=["GAME_ID", "GAME_DATE", "TEAM_ABBREVIATION", "MATCHUP", "PTS", "WL"])


def test_pivot_regular_game():
    games = pivot_games(raw([
        ("001", "2024-10-22", "BOS", "BOS vs. NYK", 132, "W"),
        ("001", "2024-10-22", "NYK", "NYK @ BOS", 109, "L"),
    ]))
    assert len(games) == 1
    g = games.iloc[0]
    assert (g.home, g.away, g.home_pts, g.away_pts, g.home_win) == ("BOS", "NYK", 132, 109, 1)
    assert not g.neutral_site


def test_pivot_neutral_site_uses_designated_home():
    # Neutral-site games show "AWAY @ HOME" on both rows.
    games = pivot_games(raw([
        ("002", "2025-01-23", "IND", "SAS @ IND", 110, "L"),
        ("002", "2025-01-23", "SAS", "SAS @ IND", 140, "W"),
    ]))
    g = games.iloc[0]
    assert (g.home, g.away, g.home_win) == ("IND", "SAS", 0)
    assert g.neutral_site


def test_pivot_rejects_incomplete_game():
    with pytest.raises(ValueError, match="exactly one home"):
        pivot_games(raw([("003", "2024-10-22", "BOS", "BOS vs. NYK", 100, "W")]))
