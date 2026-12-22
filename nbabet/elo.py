"""Leak-free Elo ratings for NBA teams.

Each game gets the ratings both teams had *before* tip-off; the update after the
final score only affects later games. Margin-of-victory scaling and between-season
regression to the mean follow the well-known FiveThirtyEight NBA Elo design.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

MEAN_RATING = 1500.0


@dataclass(frozen=True)
class EloParams:
    k: float = 20.0               # update size
    home_adv: float = 100.0       # Elo points added to the home side (0 at neutral sites)
    carryover: float = 0.75       # share of rating kept between seasons (rest regresses to mean)
    mov: bool = True              # scale updates by margin of victory


def expected(diff: np.ndarray | float) -> np.ndarray | float:
    """P(win) for a side with an Elo edge of `diff` points."""
    return 1.0 / (1.0 + 10 ** (-np.asarray(diff) / 400.0))


def mov_multiplier(margin: int, winner_elo_edge: float) -> float:
    """Bigger wins move ratings more; damped when the favorite wins (autocorrelation fix)."""
    return ((abs(margin) + 3) ** 0.8) / (7.5 + 0.006 * winner_elo_edge)


def run_elo(games: pd.DataFrame, params: EloParams = EloParams()) -> pd.DataFrame:
    """Add pre-game ratings and Elo win probability to a date-ordered games frame.

    Needs columns: season, date, home, away, home_pts, away_pts, neutral_site.
    Adds: elo_home, elo_away, elo_diff (home - away, no home bonus), p_elo.
    """
    games = games.sort_values(["date", "game_id"]).reset_index(drop=True)
    ratings: dict[str, float] = {}
    season = None
    n = len(games)
    elo_home, elo_away, p = np.empty(n), np.empty(n), np.empty(n)

    for i, g in enumerate(games.itertuples(index=False)):
        if g.season != season:  # new season: pull every team toward the mean
            ratings = {t: MEAN_RATING + params.carryover * (r - MEAN_RATING) for t, r in ratings.items()}
            season = g.season
        rh = ratings.setdefault(g.home, MEAN_RATING)
        ra = ratings.setdefault(g.away, MEAN_RATING)
        hfa = 0.0 if g.neutral_site else params.home_adv
        p_home = float(expected(rh + hfa - ra))
        elo_home[i], elo_away[i], p[i] = rh, ra, p_home

        margin = g.home_pts - g.away_pts
        result = 1.0 if margin > 0 else 0.0
        mult = 1.0
        if params.mov:
            winner_edge = (rh + hfa - ra) if margin > 0 else (ra - rh - hfa)
            mult = mov_multiplier(margin, winner_edge)
        shift = params.k * mult * (result - p_home)
        ratings[g.home] = rh + shift
        ratings[g.away] = ra - shift

    out = games.copy()
    out["elo_home"], out["elo_away"] = elo_home, elo_away
    out["elo_diff"] = elo_home - elo_away
    out["p_elo"] = p
    return out
