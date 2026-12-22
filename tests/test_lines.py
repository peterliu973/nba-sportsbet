import numpy as np
import pandas as pd
import pytest

from nbabet.lines import (add_vig, american_to_decimal, ats_result, prob_to_american, prob_to_spread,
                          round_half, spread_bets)
from nbabet.market import SpreadModel, american_to_prob


def test_prob_to_american():
    assert prob_to_american([0.6, 0.4, 0.5]) == pytest.approx([-150, 150, -100])


def test_american_round_trip():
    p = np.array([0.1, 0.35, 0.5, 0.72, 0.95])
    assert american_to_prob(prob_to_american(p)) == pytest.approx(p)


def test_decimal_odds():
    assert american_to_decimal([-110, 150, -200]) == pytest.approx([1 + 100 / 110, 2.5, 1.5])


def test_vig_adds_hold_to_both_sides():
    home, away = add_vig([0.5, 0.7], hold=0.04)
    total = american_to_prob(home) + american_to_prob(away)
    assert total == pytest.approx([1.04, 1.04])
    assert home[0] == pytest.approx(-108.33, abs=0.01)  # a coin flip with 4% hold is about -108 each


def test_spread_inverts_spread_model():
    model = SpreadModel(intercept=0.0, slope=-0.15, n_games=0, seasons=(0, 0))
    spreads = np.array([-12.0, -3.5, 0.0, 6.0])
    assert prob_to_spread(model.predict(spreads), model) == pytest.approx(spreads)


def test_round_half():
    assert list(round_half([-3.3, -3.2, 0.2, 7.76])) == [-3.5, -3.0, 0.0, 8.0]


def test_ats_result():
    # home -5.5: win by 6 covers, win by 5 doesn't; home +3 losing by 3 pushes
    assert list(ats_result([6, 5, -3], [-5.5, -5.5, 3.0])) == [1, -1, 0]


def test_spread_bets_take_the_model_side():
    df = pd.DataFrame({
        "market_spread": [-3.0, -3.0, -3.0],
        "spread_diff": [-2.0, 2.0, -2.0],     # model likes home, away, home
        "home_margin": [10, 10, -1],          # home covers, home covers, away covers
    })
    out = spread_bets(df, thresholds=(1,)).iloc[0]
    assert (out["bets"], out["wins"], out["losses"]) == (3, 1, 2)
    assert out["ROI"] == pytest.approx((100 / 110 - 2) / 3)
