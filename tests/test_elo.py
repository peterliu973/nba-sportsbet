import pandas as pd
import pytest

from nbabet.elo import EloParams, expected, run_elo
from nbabet.features import add_rest, mark_bubble


def games(rows):
    df = pd.DataFrame(rows, columns=["game_id", "season", "date", "home", "away", "home_pts", "away_pts"])
    df["date"] = pd.to_datetime(df["date"])
    df["neutral_site"] = False
    return df


SCHEDULE = [
    ("g1", "2023-24", "2023-11-01", "BOS", "NYK", 110, 100),
    ("g2", "2023-24", "2023-11-02", "NYK", "BOS", 105, 100),
    ("g3", "2023-24", "2023-11-05", "BOS", "NYK", 120, 90),
]


def test_pregame_rating_ignores_own_result():
    """Changing a game's score must not change that game's own prediction."""
    a = run_elo(games(SCHEDULE))
    flipped = [list(r) for r in SCHEDULE]
    flipped[1][5], flipped[1][6] = 80, 130  # g2 becomes a blowout loss for NYK
    b = run_elo(games(flipped))
    assert a.loc[1, "p_elo"] == b.loc[1, "p_elo"]
    assert a.loc[2, "p_elo"] != b.loc[2, "p_elo"]  # ...but later games do see it


def test_first_game_uses_home_advantage_only():
    out = run_elo(games(SCHEDULE), EloParams(home_adv=100))
    assert out.loc[0, "p_elo"] == pytest.approx(expected(100))


def test_ratings_are_zero_sum():
    out = run_elo(games(SCHEDULE))
    assert out.loc[2, "elo_home"] + out.loc[2, "elo_away"] == pytest.approx(3000)


def test_neutral_site_drops_home_advantage():
    g = games(SCHEDULE[:1])
    g["neutral_site"] = True
    assert run_elo(g).loc[0, "p_elo"] == pytest.approx(0.5)


def test_season_carryover_regresses_to_mean():
    rows = [("g1", "2022-23", "2023-04-01", "BOS", "NYK", 130, 90),
            ("g2", "2023-24", "2023-10-25", "BOS", "NYK", 100, 99)]
    kept = run_elo(games(rows), EloParams(carryover=1.0)).loc[1, "elo_home"]  # BOS after g1
    halved = run_elo(games(rows), EloParams(carryover=0.5)).loc[1, "elo_home"]
    assert kept > 1500
    assert halved - 1500 == pytest.approx(0.5 * (kept - 1500))


def test_rest_days_and_back_to_back():
    out = add_rest(games(SCHEDULE))
    assert list(out["home_rest"]) == [4, 1, 3]  # opener capped at 4, g2 is a back-to-back
    assert list(out["away_rest"]) == [4, 1, 3]


def test_bubble_games_marked_neutral():
    g = games([("g1", "2019-20", "2020-08-01", "LAL", "LAC", 100, 99),
               ("g2", "2019-20", "2020-03-01", "LAL", "LAC", 100, 99)])
    assert list(mark_bubble(g)["neutral_site"]) == [True, False]
