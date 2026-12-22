"""Historical NBA betting lines from the Kaggle dataset by cviaxmiwnptr.

Coverage note (checked 2026-12): moneylines exist through January 2023 only.
From the 2023-24 season on, the dataset has spreads and totals but no moneylines.
"""

from pathlib import Path

import pandas as pd

from nbabet import RAW_DIR
from nbabet.teams import to_nba

DATASET = "cviaxmiwnptr/nba-betting-data-october-2007-to-june-2024"
ODDS_DIR = RAW_DIR / "kaggle_odds"


def season_end_year(season: str) -> int:
    """'2024-25' -> 2025. The dataset's `season` column is the end year."""
    start = int(season.split("-")[0])
    return start + 1


def find_odds_file(odds_dir: Path = ODDS_DIR) -> Path | None:
    files = sorted(odds_dir.glob("nba_*.csv"))
    return files[-1] if files else None


def download_odds(odds_dir: Path = ODDS_DIR, force: bool = False) -> Path:
    """Download the dataset with the Kaggle API (anonymous download works for
    this public dataset). Skips the download if the CSV is already present."""
    existing = find_odds_file(odds_dir)
    if existing and not force:
        return existing

    from kaggle.api.kaggle_api_extended import KaggleApi

    api = KaggleApi()
    api.authenticate()
    odds_dir.mkdir(parents=True, exist_ok=True)
    api.dataset_download_files(DATASET, path=str(odds_dir), unzip=True, quiet=False, force=force)
    path = find_odds_file(odds_dir)
    if path is None:
        raise FileNotFoundError(f"No nba_*.csv found in {odds_dir} after download")
    return path


def read_odds_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def home_spread(whos_favored: pd.Series, spread: pd.Series) -> pd.Series:
    """Spread from the home team's side: negative when home is favored."""
    sign = whos_favored.map({"home": -1.0, "away": 1.0})
    if sign.isna().any():
        bad = whos_favored[sign.isna()].unique()
        raise ValueError(f"Unexpected whos_favored values: {bad}")
    return sign * spread.abs()


def normalize_odds(raw: pd.DataFrame) -> pd.DataFrame:
    """Map team codes and put every line on the home team's side."""
    return pd.DataFrame({
        "season": raw["season"].values,
        "date": pd.to_datetime(raw["date"]).dt.normalize().values,
        "home": raw["home"].map(to_nba).values,
        "away": raw["away"].map(to_nba).values,
        "odds_home_pts": raw["score_home"].values,
        "odds_away_pts": raw["score_away"].values,
        "home_spread": home_spread(raw["whos_favored"], raw["spread"]).values,
        "total": raw["total"].values,
        "ml_home": raw["moneyline_home"].values,
        "ml_away": raw["moneyline_away"].values,
    })


def load_odds(season: str, path: Path | None = None) -> pd.DataFrame:
    """Regular-season lines for one season like "2024-25"."""
    path = path or download_odds()
    raw = read_odds_csv(path)
    raw = raw[(raw["season"] == season_end_year(season)) & raw["regular"]]
    if raw.empty:
        raise ValueError(f"No regular-season odds rows for {season} in {path.name}")
    return normalize_odds(raw).reset_index(drop=True)
