"""Turn betting lines into market win probabilities, and score probabilities."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from nbabet.odds import home_spread


def american_to_prob(odds: pd.Series | np.ndarray) -> np.ndarray:
    """Implied probability of American odds, vig included (-150 -> 0.6)."""
    o = np.asarray(odds, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):  # np.where evaluates both branches
        return np.where(o < 0, -o / (-o + 100.0), 100.0 / (o + 100.0))


def no_vig_home_prob(ml_home, ml_away) -> np.ndarray:
    """Home win probability with the bookmaker margin removed proportionally."""
    ph, pa = american_to_prob(ml_home), american_to_prob(ml_away)
    return ph / (ph + pa)


@dataclass(frozen=True)
class SpreadModel:
    """P(home win) = sigmoid(intercept + slope * home_spread)."""

    intercept: float
    slope: float
    n_games: int
    seasons: tuple[int, int]

    def predict(self, spread) -> np.ndarray:
        z = self.intercept + self.slope * np.asarray(spread, dtype=float)
        return 1.0 / (1.0 + np.exp(-z))


def fit_spread_model(raw_odds: pd.DataFrame, before_season: int) -> SpreadModel:
    """Fit the market's own spread -> moneyline-probability mapping.

    Uses only games from seasons before `before_season` (end-year) that have both
    a spread and valid moneylines, so the target season never leaks into the fit.
    Fit is least squares on the logit of the no-vig moneyline probability.
    """
    df = raw_odds[raw_odds["season"] < before_season].dropna(
        subset=["moneyline_home", "moneyline_away", "spread"]
    )
    # Valid American odds have |odds| >= 100; anything else is a data error.
    df = df[(df["moneyline_home"].abs() >= 100) & (df["moneyline_away"].abs() >= 100)]
    if len(df) < 1000:
        raise ValueError(f"Only {len(df)} games with moneylines before {before_season}")

    p = np.clip(no_vig_home_prob(df["moneyline_home"], df["moneyline_away"]), 1e-4, 1 - 1e-4)
    x = home_spread(df["whos_favored"], df["spread"]).to_numpy()
    slope, intercept = np.polyfit(x, np.log(p / (1 - p)), 1)
    return SpreadModel(float(intercept), float(slope), len(df),
                       (int(df["season"].min()), int(df["season"].max())))


def log_loss(y, p, eps: float = 1e-15) -> float:
    y, p = np.asarray(y, float), np.clip(np.asarray(p, float), eps, 1 - eps)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y, p) -> float:
    y, p = np.asarray(y, float), np.asarray(p, float)
    return float(np.mean((p - y) ** 2))
