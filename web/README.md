# web

A static page with my model's line next to the market's for every backtest game. It's plain HTML, CSS and JavaScript with no libraries and no build step.

```bash
python -m nbabet.backtest      # walk-forward predictions
python -m nbabet.lines         # probabilities -> spreads and moneylines
python -m nbabet.injuries --season 2019-20 ... --season 2024-25   # official injury reports
python -m nbabet.injury_model  # injury-aware predictions, 2020-21 on
python -m nbabet.lines --model injury
python -m nbabet.export_web    # writes web/data.js
```

Then open `web/index.html` in a browser. It works straight from disk. The data is loaded as a script (`data.js`) rather than JSON because browsers block `fetch()` on `file://` pages.

## What's on it

- **Team picker:** all 30 logos, split East/West. Picking a team filters everything to its games and repaints the page in its colors: the header, stripe, buttons and highlights. The header shows the team's record for the season.
- **Model switch:** "With injury report" (the default; 2020-21 on, when the NBA's reports exist) or "Without" (the base Elo + rest model, all 13 seasons). Switching changes every number, chart and line on the page. Without injury data the page falls back to the base model.
- **Filters** (season and game type) apply to everything below them. They're stored in the URL along with the team and model, e.g. `index.html?model=base&season=all&team=BOS&games=final`.
- **Tiles:** my log loss, the market's, the gap, average distance from the market spread, and how often my side covered the market spread. With the injury model, a sixth tile shows the log loss saved compared with the base model on the same games. The base model here is the one from the 13-season backtest, so the saving differs slightly from the README's like-for-like test, which refits the base model on the same seasons.
- **Log loss by season:** my model vs. the market; with the injury model, the base model as a dashed reference line. Hover, or focus the chart and use the arrow keys, to read each season.
- **Calibration:** predicted vs. actual home-win rate in 10-point buckets. For one team in one season (82 games) there are too few games per bucket, so it uses that team's games from every season and says so.
- **Where my line misses:** spread error by situation (end of season, back-to-backs, big favorites, and from 2020-21 games where a team was missing 10+ Game Score).
- **Games:** every game with both lines, the result, which line came closer, and (2020-21 on) the key players out for each side: players the last pre-tip injury report had as out, doubtful or questionable, whose expected loss is at least 1 Game Score. Hover a name for the details. Sortable and paged. The market moneyline column is hidden when the view has none (the odds data stops in January 2023).

Every number is computed in the browser from the per-game rows. They match the Python output: for example, pooled log loss is 0.6138 for my model and 0.5939 for the market.

Charts use the first two slots of a colorblind-safe palette (blue = my model, orange = the market), with light and dark themes. Each chart has a table view. Team colors change only the page around the data, never the chart series, so blue always means my model. The accent is the first team color with at least 3:1 contrast against the background, which matters for teams like the Nets and Spurs.

Team colors live in `teams.js`. Team names and NBA ids come from `nba_api` through `data.js`. Logos load from the NBA's CDN (`cdn.nba.com/logos/nba/<id>/global/L/logo.svg`). With no network, a monogram in the team's colors takes their place.

## Hosting on GitHub Pages

The page uses only relative paths, so GitHub Pages can serve it as is. Use Settings → Pages → Deploy from a branch → `main`, folder `/ (root)`. It will be at `https://<user>.github.io/nba-sportsbet/web/`.

Team names and logos are NBA trademarks. The page links to the logos rather than copying them, and its footer says the project isn't affiliated with the NBA. That's the usual setup for a fan or portfolio project, but it's your call before you make the page public.

`web/data.js` is committed so the page works on Pages without running the pipeline. It contains betting lines derived from the Kaggle "NBA Betting Data" dataset, credited in the page footer. Re-run `python -m nbabet.export_web` and commit it again after the model changes.
