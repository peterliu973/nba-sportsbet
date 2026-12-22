import pytest

from nbabet.teams import KAGGLE_TO_NBA, NBA_TEAMS, to_nba


def test_all_30_teams_mapped_one_to_one():
    assert len(KAGGLE_TO_NBA) == 30
    assert set(KAGGLE_TO_NBA.values()) == NBA_TEAMS


def test_irregular_codes():
    assert to_nba("gs") == "GSW"
    assert to_nba("utah") == "UTA"
    assert to_nba(" WSH ") == "WAS"


def test_unknown_code_raises():
    with pytest.raises(ValueError, match="nj"):
        to_nba("nj")
