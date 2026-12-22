import numpy as np
import pandas as pd
import pytest

from nbabet.build_dataset import join_games_odds
from nbabet.market import american_to_prob, no_vig_home_prob
from nbabet.odds import home_spread


def games():
    return pd.DataFrame({
        "game_id": ["g1", "g2", "g3"],
        "date": pd.to_datetime(["2024-11-01", "2024-11-02", "2024-11-03"]),
        "home": ["BOS", "LAL", "MIA"],
        "away": ["NYK", "GSW", "ORL"],
        "home_pts": [110, 100, 99],
        "away_pts": [100, 105, 90],
    })


def odds(rows):
    df = pd.DataFrame(rows, columns=["date", "home", "away", "odds_home_pts", "odds_away_pts"])
    df["date"] = pd.to_datetime(df["date"])
    df["home_spread"], df["total"], df["ml_home"], df["ml_away"] = -3.5, 220.5, np.nan, np.nan
    return df


def test_exact_fuzzy_and_unmatched():
    o = odds([
        ("2024-11-01", "BOS", "NYK", 110, 100),   # exact
        ("2024-11-03", "LAL", "GSW", 100, 105),   # one day off -> fuzzy
        ("2024-12-25", "MIA", "ORL", 99, 90),     # too far -> unmatched
    ])
    merged, rep = join_games_odds(games(), o)
    assert (rep.exact, rep.fuzzy) == (1, 1)
    assert list(rep.unmatched_games["game_id"]) == ["g3"]
    assert len(rep.unused_odds) == 1
    assert list(merged["match_type"].fillna("none")) == ["exact", "fuzzy", "none"]


def test_score_conflict_flagged():
    o = odds([("2024-11-01", "BOS", "NYK", 111, 100)])
    _, rep = join_games_odds(games(), o)
    assert list(rep.score_conflicts["game_id"]) == ["g1"]


def test_duplicate_odds_rejected():
    o = odds([("2024-11-01", "BOS", "NYK", 110, 100)] * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        join_games_odds(games(), o)


def test_home_spread_sign():
    s = home_spread(pd.Series(["home", "away"]), pd.Series([5.5, 3.0]))
    assert list(s) == [-5.5, 3.0]


def test_odds_conversion():
    assert american_to_prob([-150, 150]) == pytest.approx([0.6, 0.4])
    # -110/-110 has vig; removing it gives a coin flip.
    assert no_vig_home_prob([-110], [-110]) == pytest.approx([0.5])
