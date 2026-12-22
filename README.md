# nba-sportsbet

What's the chance the home team wins tonight? This project builds that number for NBA games, turns it into a betting line, and compares it with the market. It is built step by step, from an Elo baseline up to an LLM agent that reads injury reports. The goal is not to beat Vegas. It is to measure how close a careful model gets, and where it misses.

## Status

| Step | What | State |
|---|---|---|
| 1 | Games + betting lines in one table | **done** (2024-25) |
| 2 | Elo ratings + logistic regression (rest days, home court) | **done**: 0.6046 log loss vs. market 0.5823 |
| 3 | Backtest: train on older seasons, test on a newer one; log loss + calibration | started (one held-out season) |
| 4 | Convert probabilities to American odds with vig; compare to market lines | planned |
| 5 | LLM injury agent; measure whether it improves the model | planned |
| — | Web page: my line vs. the market line, per game | planned |

## Step 1 result: 2024-25

`python -m nbabet.build_dataset --season 2024-25`

| | |
|---|---|
| Regular-season games (nba_api) | 1,230 |
| Matched to betting lines | 1,230 (100%, all exact on date + teams) |
| Score disagreements between the two sources | 0 |
| Home win rate | 54.4% |
| Market log loss | **0.5823** |
| Market Brier score | 0.1995 |
| Log loss of always predicting the home win rate | 0.6893 |

The market's 0.582 is the number to beat in step 3.

### Data notes

- **Games** come from stats.nba.com via [`nba_api`](https://github.com/swar/nba_api) (`LeagueGameFinder`). Neutral-site games (Paris, Mexico City, NBA Cup knockouts in Las Vegas) show `@` on both teams' rows. The pipeline reads the designated home team from the matchup text and sets `neutral_site = True`.
- **Lines** come from the Kaggle dataset [NBA Betting Data](https://www.kaggle.com/datasets/cviaxmiwnptr/nba-betting-data-october-2007-to-june-2024) (2007–2026; the 2023-25 lines are sourced from ESPN). The dataset doesn't say whether these are opening or closing lines.
- **There are no moneylines after January 2023.** For 2023-24 onward the dataset has only spreads and totals. So the market win probability for 2024-25 comes from the spread: `P(home) = sigmoid(a + b · home_spread)`. The coefficients are fit on 19,807 games from 2008–2023 that have both a spread and moneylines, using the no-vig moneyline probability as the target, so the market's own prices set the mapping and the target season never enters the fit. Current fit: `a = +0.006, b = -0.150`, so a 7-point home favorite comes out at about 74%.

## Step 2 result: Elo + logistic regression

`python -m nbabet.baseline --test 2024-25`

- **Seasons:** 2014-15 only warms up the ratings. 2015-16 through 2023-24 (10,749 games) are for tuning and fitting. 2024-25 is held out and scored once.
- **Elo:** each game gets the ratings from before tip-off. Updates are scaled by margin of victory, and ratings regress toward 1500 between seasons. A grid search on training-season log loss picked K = 15, home advantage = 50 Elo points, and carryover = 0.75, all inside the grid.
- **Logistic regression:** inputs are the Elo gap (without the home bonus), home court, a back-to-back flag for each team, and the rest-day difference. It is fit two ways, on all training seasons and on the last three only.

| 2024-25 (held out) | Log loss | Brier | Accuracy |
|---|---|---|---|
| Always predict the recent home win rate (55.6%) | 0.6896 | 0.2482 | 54.4% |
| Elo alone | 0.6102 | 0.2115 | 66.8% |
| Elo + logistic regression (all training seasons) | 0.6065 | 0.2100 | 67.0% |
| **Elo + logistic regression (last 3 seasons)** | **0.6046** | **0.2091** | **67.0%** |
| Market (from the spread) | 0.5823 | 0.1995 | 69.4% |

What the numbers say:

- **The baseline is 0.022 log loss behind the market.** It's well calibrated: games it priced at 60–70% went to the home team 68% of the time. The gap is information Elo doesn't have, mostly injuries, rest decisions and trades. Step 5 targets that.
- **Rest matters.** The away team playing the second night of a back-to-back adds about +0.27 to +0.31 to the home team's log-odds. The home team on a back-to-back costs it -0.16 to -0.32.
- **Home court has shrunk.** Home teams won about 58–59% before 2020 and about 54% since. A regression trained only on the last three seasons beats one trained on all nine, mainly because its home-court effect is smaller.
- **Neutral sites:** `nba_api` doesn't flag the 2020 Orlando bubble games, so they are marked neutral by date (from 2020-07-30).

Predictions for every test game: `data/processed/predictions_2024-25.csv`.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements.txt
python -m nbabet.build_dataset --season 2024-25
python -m nbabet.baseline --test 2024-25
pytest
```

The Kaggle dataset is public and downloads without a login. If Kaggle starts requiring one, run `kaggle auth login`.

Output: `data/processed/games_odds_2024-25.csv` (not committed). Columns: `game_id, date, home, away, home_pts, away_pts, neutral_site, home_win, home_spread, total, ml_home, ml_away, match_type, p_home_market, p_source`.

## Layout

```
nbabet/
  teams.py          Kaggle team codes -> NBA tricodes (unknown codes raise)
  games.py          nba_api pull (cached), one row per game
  odds.py           Kaggle download + normalization to the home side
  market.py         American odds <-> probability, spread model, log loss / Brier
  build_dataset.py  join, match report, market benchmark
  elo.py            leak-free pre-game Elo ratings
  features.py       rest days, back-to-backs, bubble neutral sites
  baseline.py       Elo tuning, logistic regression, held-out evaluation
tests/              team map, pivot, join, odds conversion, Elo leakage, rest days
web/                future model-vs-market page
```

## Rules for later steps

- **No leakage.** Every feature for a game must be computable before tip-off: ratings updated only through the previous day, and injury reports timestamped before the game.
- **Time-ordered evaluation.** Train on earlier seasons, test on a later one; never shuffle.
- **Same yardstick.** Report log loss and calibration next to the market benchmark above.

## Step 5 design: the injury agent

Two parts, kept apart so the backtest stays honest:

- **Historical extraction (for the backtest).** The NBA publishes timestamped injury report PDFs several times a day. For each game, take the last report before tip-off and extract `player, team, status, reason, report_time` with Claude using structured outputs, run through the Batches API. A plain rule-based PDF parser is the baseline. Both are graded on about 50 hand-labeled reports, and cost per season is tracked.
- **Live news agent (forward-test only).** A Claude Managed Agent with web search runs before tip-off. It reads team and beat-writer news for late scratches and game-time decisions and outputs the same schema. It is **never** used in backtests: a web search today returns articles written after the game.

Feature: for each team, missing value = Σ (status weight × player value), and the model gets the home value minus the away value. Player value is computed only from games before that date. Status weights come from how often "Questionable" players actually played. The test is the change in test-season log loss with and without the feature. The market already prices injuries in, so the realistic gain is over my own baseline, not over Vegas.
