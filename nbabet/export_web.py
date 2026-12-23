"""Export per-game lines for the static web page.

    python -m nbabet.export_web

Writes web/data.js, which sets `window.NBA_DATA`. A script file rather than JSON so
web/index.html works when opened straight from disk (browsers block fetch() on file://).
"""

import json
from datetime import date

import numpy as np
import pandas as pd

from nbabet import PROCESSED_DIR, ROOT
from nbabet.lines import INJURY_COL, MODEL_COL

OUT = ROOT / "web" / "data.js"

# Column order of each game row in the export; the page reads rows by these names.
COLUMNS = ["season", "date", "home", "away", "margin", "p_model", "p_market", "my_spread",
           "mkt_spread", "my_ml_home", "my_ml_away", "mkt_ml_home", "mkt_ml_away",
           "home_rest", "away_rest", "days_left",
           # injury-report model, 2020-21 on (null before): its lines, each side's expected
           # missing value, and the players behind it as [home list, away list] of
           # [index into payload["players"], status letter, value]
           "p_inj", "my_spread_inj", "my_ml_home_inj", "my_ml_away_inj", "home_missing", "away_missing", "out"]
MIN_SHOWN = 1.0       # list a player only if his expected missing Game Score is at least this
SHOWN_STATUSES = ("Out", "Doubtful", "Questionable")  # Probable/Available count in the model, but aren't "out"
MAX_SHOWN = 4         # per team


def _clean(v):
    """JSON-safe scalar: NaN -> None, numpy types -> Python."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return None if np.isnan(v) else float(v)
    return v


def injury_columns(inj_lines: pd.DataFrame | None, preds: pd.DataFrame | None,
                   players: pd.DataFrame | None, games: pd.DataFrame, names: dict[str, int]) -> pd.DataFrame:
    """Per game_id: injury-model lines, missing value per side, and the listed players
    (names are added to `names`, name -> index, so each is stored once)."""
    out = pd.DataFrame({"game_id": games["game_id"].to_numpy()})
    if inj_lines is not None:
        out = out.merge(pd.DataFrame({
            "game_id": inj_lines["game_id"],
            "p_inj": inj_lines["p_model"].round(4),
            "my_spread_inj": inj_lines["model_spread"].round(2),
            "my_ml_home_inj": inj_lines["model_ml_home"],
            "my_ml_away_inj": inj_lines["model_ml_away"],
        }), on="game_id", how="left")
    if preds is not None:
        out = out.merge(pd.DataFrame({"game_id": preds["game_id"],
                                      "home_missing": preds["home_missing_value"].round(1),
                                      "away_missing": preds["away_missing_value"].round(1)}),
                        on="game_id", how="left")
    if players is not None:
        side = games.set_index("game_id")["home"]
        p = players[(players["missing"] >= MIN_SHOWN) & players["status"].isin(SHOWN_STATUSES)]
        p = p.sort_values("missing", ascending=False)
        p = p.groupby(["game_id", "team_code"]).head(MAX_SHOWN)
        lists: dict[str, list] = {}
        for g, team, name, status, value in p[["game_id", "team_code", "name", "status", "value"]].itertuples(index=False):
            idx = names.setdefault(name, len(names))
            lists.setdefault(g, [[], []])[0 if side.get(g) == team else 1].append([idx, status[0], round(float(value), 1)])
        out["out"] = out["game_id"].map(lists)
    for c in COLUMNS[COLUMNS.index("p_inj"):]:
        if c not in out:
            out[c] = None
    return out


def build_export(lines: pd.DataFrame, inj_lines: pd.DataFrame | None = None, preds: pd.DataFrame | None = None,
                 players: pd.DataFrame | None = None) -> dict:
    df = lines.sort_values(["date", "home"]).copy()
    dates = pd.to_datetime(df["date"])
    df["days_left"] = (dates.groupby(df["season"]).transform("max") - dates).dt.days
    out = pd.DataFrame({
        "season": df["season"],
        "date": dates.dt.strftime("%Y-%m-%d"),
        "home": df["home"],
        "away": df["away"],
        "margin": df["home_margin"].astype(int),
        "p_model": df["p_model"].round(4),
        "p_market": df["p_market"].round(4),
        "my_spread": df["model_spread"].round(2),  # unrounded; the page rounds for display
        "mkt_spread": df["market_spread"],
        "my_ml_home": df["model_ml_home"],
        "my_ml_away": df["model_ml_away"],
        "mkt_ml_home": df["market_ml_home"],
        "mkt_ml_away": df["market_ml_away"],
        "home_rest": df["home_rest"].astype(int),
        "away_rest": df["away_rest"].astype(int),
        "days_left": df["days_left"].astype(int),
    })
    names: dict[str, int] = {}
    if "game_id" in df:
        inj = injury_columns(inj_lines, preds, players, df[["game_id", "home"]], names)
        for c in inj.columns.drop("game_id"):
            out[c] = inj[c].to_numpy()
    out = out.reindex(columns=COLUMNS)
    rows = [[_clean(v) for v in row] for row in out.itertuples(index=False, name=None)]
    return {
        "generated": date.today().isoformat(),
        "model": "Elo + logistic regression (rest, home court), refit each season on earlier seasons only",
        "injury_model": "the same plus the official NBA injury report (expected missing Game Score, home minus away), 2020-21 on",
        "columns": COLUMNS,
        "seasons": sorted(out["season"].unique().tolist()),
        "games": rows,
        "teams": team_meta(),
        "players": list(names),
    }


def team_meta() -> dict:
    """NBA team id (for logo URLs), full name and nickname, from nba_api's offline team list."""
    from nba_api.stats.static import teams

    return {t["abbreviation"]: {"id": t["id"], "name": t["full_name"], "nickname": t["nickname"]}
            for t in teams.get_teams()}


def main() -> None:
    path = PROCESSED_DIR / "lines.csv"
    if not path.exists():
        raise SystemExit("Run `python -m nbabet.backtest` and `python -m nbabet.lines` first.")
    def optional(name):
        p = PROCESSED_DIR / name
        return pd.read_csv(p, dtype={"game_id": str}) if p.exists() else None

    payload = build_export(pd.read_csv(path, dtype={"game_id": str}), optional("lines_injury.csv"),
                           optional("injury_predictions.csv"), optional("injury_players.csv"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    OUT.write_text(f"// Generated by `python -m nbabet.export_web` ({MODEL_COL}, {INJURY_COL}). Do not edit.\n"
                   f"window.NBA_DATA = {body};\n", encoding="utf-8")
    with_inj = sum(row[COLUMNS.index("p_inj")] is not None for row in payload["games"])
    print(f"wrote web/{OUT.name}: {len(payload['games'])} games ({with_inj} with the injury model), "
          f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
