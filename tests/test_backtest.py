import numpy as np
import pandas as pd
import pytest

from nbabet import backtest
from nbabet.features import add_rest
from nbabet.teams import to_franchise

SEASONS = ["2010-11", "2011-12", "2012-13", "2013-14"]
TEAMS = ["BOS", "NYK", "LAL", "MIA"]


def synthetic_games(seed=0):
    rng = np.random.default_rng(seed)
    rows, gid = [], 0
    for s_i, season in enumerate(SEASONS):
        start = pd.Timestamp(f"{2010 + s_i}-11-01")
        for day in range(40):
            home, away = rng.choice(TEAMS, 2, replace=False)
            h, a = rng.integers(85, 125, 2)
            if h == a:
                h += 1
            rows.append((f"g{gid:04d}", season, start + pd.Timedelta(days=day), home, away, int(h), int(a)))
            gid += 1
    df = pd.DataFrame(rows, columns=["game_id", "season", "date", "home", "away", "home_pts", "away_pts"])
    df["neutral_site"] = False
    df["home_win"] = (df["home_pts"] > df["away_pts"]).astype(int)
    return add_rest(df)


def fold(games, monkeypatch):
    monkeypatch.setattr(backtest, "ELO_GRID", {"k": [10, 30], "home_adv": [0, 100], "carryover": [0.5, 0.9]})
    base, runs = backtest.elo_runs(games)
    market = pd.DataFrame({"game_id": games["game_id"], "home_spread": -1.5, "total": 220.5,
                           "ml_home": -120, "ml_away": 100, "p_home_market": 0.5,
                           "p_home_spread": 0.5, "p_source": "moneyline"})
    return backtest.run_fold(base, runs, SEASONS[1:3], SEASONS[3], recent=1, market=market)


def test_test_season_results_do_not_leak(monkeypatch):
    games = synthetic_games()
    test_a, params_a = fold(games, monkeypatch)

    # Flip every result in the test season.
    flipped = games.copy()
    in_test = flipped["season"] == SEASONS[3]
    flipped.loc[in_test, ["home_pts", "away_pts"]] = flipped.loc[in_test, ["away_pts", "home_pts"]].values
    flipped["home_win"] = (flipped["home_pts"] > flipped["away_pts"]).astype(int)
    test_b, params_b = fold(flipped, monkeypatch)

    assert params_a == params_b  # settings were chosen without the test season
    # The opening game's prediction can only use earlier seasons, so it must not move.
    first = test_a["date"] == test_a["date"].min()
    for col in ["p_elo", "p_lr_all", "p_lr_recent", "home_rate"]:
        assert test_a.loc[first, col].to_numpy() == pytest.approx(test_b.loc[first, col].to_numpy())
    # Later games do use earlier test-season results (pre-game ratings), as they should.
    assert not np.allclose(test_a["p_elo"], test_b["p_elo"])


def test_franchise_renames():
    assert [to_franchise(a) for a in ["NJN", "NOH", "SEA", "BOS"]] == ["BKN", "NOP", "OKC", "BOS"]
    with pytest.raises(ValueError):
        to_franchise("XXX")
