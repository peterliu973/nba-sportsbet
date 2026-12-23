import json

import numpy as np
import pandas as pd

from nbabet.export_web import COLUMNS, build_export


def test_export_rows_follow_columns_and_are_json_safe():
    lines = pd.DataFrame({
        "season": ["2022-23", "2022-23"],
        "date": ["2023-04-07", "2023-04-09"],
        "home": ["BOS", "LAL"], "away": ["NYK", "GSW"],
        "home_margin": [5, -3],
        "p_model": [0.61234, 0.4], "p_market": [0.6, 0.45],
        "model_spread": [-3.214, 1.5], "market_spread": [-4.0, np.nan],
        "model_ml_home": [-158.0, 150.0], "model_ml_away": [133.0, -177.0],
        "market_ml_home": [-170.0, np.nan], "market_ml_away": [150.0, np.nan],
        "home_rest": [1, 2], "away_rest": [3, 1],
    })
    out = build_export(lines)
    assert out["columns"] == COLUMNS
    first, last = (dict(zip(COLUMNS, row)) for row in out["games"])
    assert first["days_left"] == 2 and last["days_left"] == 0   # last date of the season = 0
    assert first["my_spread"] == -3.21                           # kept unrounded to 2 dp
    assert last["mkt_spread"] is None and last["mkt_ml_home"] is None
    json.dumps(out, allow_nan=False)                             # raises if any NaN slipped through
    assert len(out["teams"]) == 30
    assert out["teams"]["BOS"] == {"id": 1610612738, "name": "Boston Celtics", "nickname": "Celtics"}


def test_injury_columns_join_by_game_and_list_key_players():
    lines = pd.DataFrame({
        "game_id": ["g1", "g2"], "season": ["2019-20", "2024-25"], "date": ["2020-01-07", "2025-01-09"],
        "home": ["BOS", "DEN"], "away": ["NYK", "LAL"], "home_margin": [5, -3],
        "p_model": [0.6, 0.55], "p_market": [0.6, 0.5], "model_spread": [-3.0, -1.5], "market_spread": [-4.0, 1.0],
        "model_ml_home": [-150.0, -120.0], "model_ml_away": [130.0, 100.0],
        "market_ml_home": [np.nan, np.nan], "market_ml_away": [np.nan, np.nan],
        "home_rest": [1, 2], "away_rest": [3, 1],
    })
    inj_lines = pd.DataFrame({"game_id": ["g2"], "p_model": [0.47], "model_spread": [0.8],
                              "model_ml_home": [118.0], "model_ml_away": [-140.0]})
    preds = pd.DataFrame({"game_id": ["g2"], "home_missing_value": [25.84], "away_missing_value": [0.0]})
    players = pd.DataFrame({"game_id": ["g2", "g2", "g2"], "team_code": ["DEN", "DEN", "LAL"],
                            "name": ["Nikola Jokić", "Bench Guy", "Max Christie"],
                            "status": ["Out", "Questionable", "Probable"],
                            "value": [25.8, 1.2, 6.0], "p_sit": [1.0, 0.45, 0.09], "missing": [25.8, 0.54, 0.54]})
    out = build_export(lines, inj_lines, preds, players)
    old, new = (dict(zip(COLUMNS, row)) for row in out["games"])
    assert old["p_inj"] is None and old["out"] is None             # no injury model before 2020-21
    assert new["p_inj"] == 0.47 and new["my_spread_inj"] == 0.8 and new["home_missing"] == 25.8
    assert new["out"] == [[[0, "O", 25.8]], []]                     # small expected losses left out
    assert out["players"] == ["Nikola Jokić"]
    json.dumps(out, allow_nan=False)
