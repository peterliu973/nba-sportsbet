# nba-sportsbet

What's the chance the home team wins tonight? This project builds that number for NBA games, turns it into a betting line, and compares it with the market. It is built step by step, from an Elo baseline up to an LLM agent that reads injury reports. The goal is not to beat Vegas. It is to measure how close a careful model gets, and where it misses.

## Status

| Step | What | State |
|---|---|---|
| 1 | Games + betting lines in one table | **done** (2024-25) |
| 2 | Elo ratings + logistic regression (rest days, home court) | **done** |
| 3 | Backtest: train on older seasons, test on a newer one; log loss + calibration | **done**: 13 seasons, 0.020 behind the market |
| 4 | Convert probabilities to American odds with vig; compare to market lines | **done**: 2.6 pts from the market on average |
| 5 | Injury reports; measure whether they improve the model | **in progress**: official reports with a free parser close 39% of the gap to the market; LLM extraction and the live agent are next |
| — | Web page: my line vs. the market line, per game | **done**: static page in [`web/`](web/) |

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

## Step 2: Elo + logistic regression

`python -m nbabet.baseline --test 2024-25`

- **Elo:** each game gets the ratings from before tip-off. Updates are scaled by margin of victory, ratings regress toward 1500 between seasons, and neutral sites get no home bonus. K, home advantage and carryover are picked by grid search on training-season log loss. With 2008-09 to 2023-24 as training seasons, the search picks K = 20, home advantage = 75 Elo points and carryover = 0.75, all inside the grid.
- **Logistic regression:** inputs are the Elo gap (without the home bonus), home court, a back-to-back flag for each team, and the rest-day difference. It is fit two ways: on all training seasons ("all") and on the last three only ("recent").
- **Rest matters.** The away team playing the second night of a back-to-back adds about +0.26 to +0.28 to the home team's log-odds. The home team on a back-to-back costs it -0.19 to -0.32.
- **Neutral sites:** `nba_api` doesn't flag the 2020 Orlando bubble games, so they are marked neutral by date (from 2020-07-30).

| 2024-25 (held out) | Log loss | Brier | Accuracy |
|---|---|---|---|
| Always predict the recent home win rate (55.6%) | 0.6896 | 0.2482 | 54.4% |
| Elo alone | 0.6137 | 0.2130 | 66.7% |
| Elo + logistic regression (all) | 0.6063 | 0.2099 | 66.8% |
| **Elo + logistic regression (recent)** | **0.6036** | **0.2087** | **67.2%** |
| Market (from the spread) | 0.5823 | 0.1995 | 69.4% |

## Step 3: walk-forward backtest, 13 seasons

`python -m nbabet.backtest` (about 15 s)

For each test season from 2012-13 to 2024-25, the Elo settings are picked and the regression is fit using **only earlier seasons**. 2007-08 is warm-up only. The test season is then scored once against that season's market. A test in `tests/test_backtest.py` flips every result in the test season and checks that the chosen settings and the opening-day predictions don't move. I also checked that the test fails when a leak is deliberately added.

| Season | Elo | Elo+LR (all) | Elo+LR (recent) | Market | Gap to market |
|---|---|---|---|---|---|
| 2012-13 | 0.5911 | 0.5903 | 0.5908 | 0.5789 | +0.012 |
| 2013-14 | 0.6051 | 0.6028 | 0.6030 | 0.5850 | +0.018 |
| 2014-15 | 0.5974 | 0.6000 | 0.5994 | 0.5733 | +0.026 |
| 2015-16 | 0.5831 | 0.5820 | 0.5824 | 0.5712 | +0.011 |
| 2016-17 | 0.6248 | 0.6233 | 0.6236 | 0.6115 | +0.012 |
| 2017-18 | 0.6159 | 0.6143 | 0.6147 | 0.5923 | +0.022 |
| 2018-19 | 0.6142 | 0.6120 | 0.6115 | 0.5930 | +0.019 |
| 2019-20 | 0.6287 | 0.6268 | 0.6259 | 0.6115 | +0.014 |
| 2020-21 | 0.6493 | 0.6460 | 0.6421 | 0.6165 | +0.026 |
| 2021-22 | 0.6387 | 0.6331 | 0.6327 | 0.6047 | +0.028 |
| 2022-23 | 0.6480 | 0.6444 | 0.6453 | 0.6243 | +0.021 |
| 2023-24 | 0.6164 | 0.6099 | 0.6092 | 0.5813 | +0.028 |
| 2024-25 | 0.6137 | 0.6063 | 0.6036 | 0.5823 | +0.021 |
| **Pooled (15,668 games)** | **0.6170** | **0.6143** | **0.6138** | **0.5939** | **+0.020** |

Always predicting the home win rate scores 0.6828 pooled. The market column uses no-vig moneylines through January 2023 and the spread after that.

What it shows:

- **The baseline is consistently behind the market, never ahead.** The gap ranges from 0.011 to 0.028. A model that beat the market in some season with no new information would point to a bug, not an edge.
- **The gap has widened since 2020.** It averaged 0.017 for 2012-13 to 2019-20 and 0.025 for 2020-21 to 2024-25. My guess is that rest decisions and late injury news now matter more, and Elo can't see either. Step 5 tests that guess.
- **The regression helps a little but reliably.** It beats raw Elo in 12 of 13 seasons, worth about 0.003 pooled.
- **The recent window helps only in recent seasons.** Overall it's close to a tie with the all-seasons fit (7 of 13 seasons, 0.6138 vs. 0.6143 pooled). But it wins 6 of the last 7 seasons, which fits home court shrinking: home teams won 57–61% of games in every season before 2020, and about 54% in four of the five full seasons since (2022-23 was the exception, at 58%).
- **Both are well calibrated.** Pooled across all 13 seasons, every probability bucket of the baseline is within 2 points of the actual home win rate.
- **The spread-based benchmark is a fair stand-in.** On 12,631 games that have both kinds of line, the spread-derived market scores 0.5976 and the moneyline 0.5957. So the 2023-25 benchmark is only about 0.002 easier than a true moneyline would be.
- **Data quality:** all 21,578 games from 2007-08 to 2024-25 match their betting line exactly on date and teams. 10 games have different final scores in the two sources, all typos on the Kaggle side (one is listed as a 95–95 tie). The winner agrees in every one, and `nba_api` scores are used as the truth.

Outputs: `data/processed/backtest_predictions.csv` (every test game) and `backtest_by_season.csv`.

## Step 4: my lines vs. the market's

`python -m nbabet.lines` (after the backtest)

Every walk-forward probability from step 3 becomes two lines:

- **Moneyline:** a fair price in American odds (60% → −150), plus a vigged price. The vig spreads the market's average moneyline hold from earlier seasons (3.5–4.2%) over both sides.
- **Point spread:** the inverse of the spread↔probability mapping from step 1, fit on earlier seasons only, and rounded to the half point for display. Spreads exist for every season, so this is the comparison that covers all 13.

Example from the last day of 2024-25 (2025-04-13):

| Game | My P(home) | My spread | Market spread | My moneyline (home / away) | Result |
|---|---|---|---|---|---|
| CHI @ PHI | 27.3% | +6.5 | +7.5 | +253 / −306 | PHI lost by 20 |
| OKC @ NOP | 11.1% | +14.0 | +13.5 | +767 / −1183 | NOP lost by 15 |
| IND @ CLE | 70.2% | −5.5 | **+6.5** | −268 / +223 | CLE lost by 8 |
| PHX @ SAC | 63.0% | −3.5 | **−15.5** | −189 / +161 | SAC won by 11 |

The first two are typical. The bold ones are the end-of-season problem below: Cleveland had already clinched the East's top seed. A home team going from my 5.5-point favorite to a 6.5-point underdog means the market expected its starters to sit.

### How close (15,665 games, 2012-13 to 2024-25)

| | |
|---|---|
| Mean distance from the market spread | 2.6 points |
| Within 1 point / within 3 points | 25% / 67% |
| Error predicting the final margin (RMSE), my spread | 13.01 points |
| Error predicting the final margin (RMSE), market spread | 12.61 points |

### Where it misses

"RMSE gap" is how many points worse my spread is than the market's at predicting the final margin.

| Situation | Games | RMSE gap |
|---|---|---|
| Final 3 days of the regular season | 350 | **1.93** |
| Days 4–7 from the end | 369 | 1.03 |
| Rest of the season | 14,946 | 0.35 |
| Market favorite by 10.5+ points | 2,430 | 0.76 |
| 2020-21 (COVID protocols, players out at short notice) | 1,080 | 0.68 |
| Home team on a back-to-back | 1,380 | 0.49 |

- **End-of-season resting is the biggest single miss.** The final 3 days are 2.2% of games but 11.9% of my extra squared error. Teams locked into a seed, or out of the race, sit their starters. The market prices that in and Elo can't.
- **Roster changes are the next one.** The team-seasons where my model and the market disagree most all follow roster news that Elo only learns about through results:
  - 2014-15 Cavaliers: LeBron's return. My model rated them 3.3 points below the market all season.
  - 2019-20 Warriors: Curry and Thompson out. 4.2 points above the market.
  - 2023-24 Grizzlies: Morant suspended and then injured. 3.6 points above the market.
- Both are information about **who is playing**, which is exactly what step 5's injury agent is meant to supply.

### Would betting the disagreements have made money? No.

| Strategy | Bets | Won | Return per bet |
|---|---|---|---|
| Bet my side at the market spread (−110) when we disagree by 0.5+ points | 13,636 | 50.1% | −4.3% ± 1.6% |
| Same, only when we disagree by 3+ points | 5,203 | 49.9% | −4.6% ± 2.6% |
| Bet the moneyline when my model sees positive expected value | 10,382 | — | −1.0% ± 3.0% |

On spreads my picks win at a coin-flip rate. 52.4% is needed to break even at −110, so the return is exactly the cost of the vig. Bigger disagreements don't help: when my model disagrees a lot with the market, the market is usually the one that knows something, like a resting star. The moneyline result can't be told apart from losing the vig. The model also thinks it has a 24% average edge on those bets, which shows how overconfident it is wherever it disagrees with the market. The market's lines may be closing lines (the dataset doesn't say), so these results don't reflect betting early at opening prices.

Output: `data/processed/lines.csv`, one row per game with my lines next to the market's. [`web/index.html`](web/) shows the same data as an interactive page, with filters by season, team and situation.

## Step 5a: official injury reports, free parser

The NBA publishes an injury report PDF three times a day through 2020-21 and hourly since. Each lists every injured or resting player with a status: Out, Doubtful, Questionable, Probable or Available. Reports go back to January 2019, so this step covers 2019-20 to 2024-25.

**Getting the right report.** Each game uses the last report stamped at least 30 minutes before tip-off. Tip times come from the NBA schedule, and the stamp is read from the report's own header, not its file name. A report was found for 99.6% of games; the misses are early tip-offs in the three-a-day years. That's 3,429 PDFs (191 MB, not committed).

**Parsing.** [nbabet/injuries.py](nbabet/injuries.py) reads word positions with pdfplumber and assigns each word to a column using the header row, so it handles the three layouts the league has used. Rows are anchored on the status column, because names, team names and reasons all wrap onto extra lines. Unknown teams or statuses stop the run instead of being skipped. 96.9% of listed players match a player who has played for that team; the rest are mostly two-way players or players hurt for the whole season.

**Feature.** A player's value is his average Game Score over his team's previous 20 games, counting 0 for the games he missed ([nbabet/players.py](nbabet/players.py)). That way a star who has been out for a month has little value left to lose: the team's recent results, and its Elo, already reflect playing without him. A team's missing value is the sum over its listed players of P(sits | status) × value. The model gets home missing value minus away missing value. How often each status sits is measured on the training seasons (range over the five folds):

| Status | Share who sat |
|---|---|
| Out | 99.6–99.9% |
| Doubtful | 98–100% |
| Questionable | 45–49% |
| Probable | 9–10% |
| Available | 12–13% |

**Test.** Walk-forward, as before: for each test season, the status weights and both regressions are fit on 2019-20 through the season before. Both models use the same training games and the same Elo; the only difference is the injury feature. Log loss on each test season (lower is better):

| Season | Games | Without injuries | With injuries | Market |
|---|---|---|---|---|
| 2020-21 | 1,080 | 0.6412 | 0.6355 | 0.6165 |
| 2021-22 | 1,230 | 0.6319 | 0.6196 | 0.6047 |
| 2022-23 | 1,230 | 0.6453 | 0.6383 | 0.6243 |
| 2023-24 | 1,230 | 0.6089 | 0.6012 | 0.5813 |
| 2024-25 | 1,230 | 0.6046 | 0.5906 | 0.5823 |
| **All 6,000** | | **0.6260** | **0.6166** | **0.6015** |

- **It helps every season.** Log loss improves by 0.0095 per game (95% interval 0.0064 to 0.0125). That's more than everything Elo + logistic regression gained over raw Elo.
- **It closes 39% of the gap to the market**, from 0.0245 to 0.0151. The market is still better: it sees late scratches after the report, lineup news, and how much each player really matters.
- **The size is sensible.** The coefficient is about −0.18 per 10 Game Score points. Losing a player like Jokić (about 26) moves a 60% home favorite to roughly 49%.
- Valuing players by minutes instead of Game Score helps a little less (0.0079).

**Lines.** `python -m nbabet.lines --model injury` turns the injury-aware probabilities into spreads and moneylines, the same way as in step 4. On the same 5,998 games:

| | Without injuries | With injuries |
|---|---|---|
| Average distance from the market spread | 2.95 pts | **2.39 pts** |
| Within 3 points of the market | 59% | **69%** |
| Error predicting the final margin (RMSE) | 13.93 | **13.71** (market 13.36) |
| Betting my side at −110 when we disagree | 49.4% won, −5.6% per bet | 49.5% won, −5.4% per bet |

The lines move most of the way toward the market's, but betting the remaining disagreements still just loses the vig. The market already knows everything in the report, and more.

**Web page.** The page now opens on the injury-report model (2020-21 on), with a switch back to the base model and all 13 seasons. The season chart adds the base model as a dashed line, a tile shows the log loss saved, and the games table lists the key players out for each side.

Output: `data/processed/injuries_<season>.csv` (each game's report lines), `injury_predictions.csv`, `injury_players.csv` and `lines_injury.csv`. Next: grade the parser against about 50 hand-checked reports, and compare Claude's extraction on the same ones.

## Setup

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements.txt
python -m nbabet.build_dataset --season 2024-25
python -m nbabet.baseline --test 2024-25
python -m nbabet.backtest
python -m nbabet.lines
python -m nbabet.injuries --season 2019-20 --season 2020-21 --season 2021-22 --season 2022-23 --season 2023-24 --season 2024-25
python -m nbabet.injury_model
python -m nbabet.lines --model injury
python -m nbabet.export_web   # then open web/index.html
pytest
```

The Kaggle dataset is public and downloads without a login. If Kaggle starts requiring one, run `kaggle auth login`.

Output: `data/processed/games_odds_2024-25.csv` (not committed). Columns: `game_id, date, home, away, home_pts, away_pts, neutral_site, home_win, home_spread, total, ml_home, ml_away, match_type, p_home_market, p_source`.

## Layout

```
nbabet/
  teams.py          Kaggle codes and old nba_api codes (NJN, SEA...) -> franchise tricodes
  games.py          nba_api pull (cached), one row per game
  odds.py           Kaggle download + normalization to the home side
  market.py         American odds <-> probability, spread model, log loss / Brier
  build_dataset.py  join, match report, market benchmark
  elo.py            leak-free pre-game Elo ratings
  features.py       rest days, back-to-backs, bubble neutral sites
  baseline.py       Elo tuning, logistic regression, one held-out season
  backtest.py       walk-forward backtest over many seasons
  lines.py          probabilities -> moneylines and spreads; comparison with the market
  export_web.py     per-game lines -> web/data.js for the page
  injuries.py       official injury report PDFs: download, parse, last report before tip-off
  players.py        player box scores, recent contribution, report name matching
  injury_model.py   walk-forward test of the injury feature
tests/              team map, pivot, join, odds and line conversions, Elo + backtest leakage, rest days,
                    injury report parsing + report choice, player values
web/                static page: my lines vs. the market's (open web/index.html)
```

## Rules for later steps

- **No leakage.** Every feature for a game must be computable before tip-off: ratings updated only through the previous day, and injury reports timestamped before the game.
- **Time-ordered evaluation.** Train on earlier seasons, test on a later one; never shuffle.
- **Same yardstick.** Report log loss and calibration next to the market benchmark above.

## Step 5 design: the injury agent

Two parts, kept apart so the backtest stays honest:

- **Historical extraction (for the backtest).** The free parser is done (Step 5a above). The NBA publishes timestamped injury report PDFs several times a day. For each game, take the last report before tip-off and extract `player, team, status, reason, report_time` with Claude using structured outputs, run through the Batches API. A plain rule-based PDF parser is the baseline. Both are graded on about 50 hand-labeled reports, and cost per season is tracked.
- **Live news agent (forward-test only).** A Claude Managed Agent with web search runs before tip-off. It reads team and beat-writer news for late scratches and game-time decisions and outputs the same schema. It is **never** used in backtests: a web search today returns articles written after the game.

Feature: for each team, missing value = Σ (status weight × player value), and the model gets the home value minus the away value. Player value is computed only from games before that date. Status weights come from how often "Questionable" players actually played. The test is the change in test-season log loss with and without the feature. The market already prices injuries in, so the realistic gain is over my own baseline, not over Vegas.
