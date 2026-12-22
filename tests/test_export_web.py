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
