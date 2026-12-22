# web

A static page with my model's line next to the market's for every backtest game. It's plain HTML, CSS and JavaScript with no libraries and no build step.

```bash
python -m nbabet.backtest      # walk-forward predictions
python -m nbabet.lines         # probabilities -> spreads and moneylines
python -m nbabet.export_web    # writes web/data.js
```

Then open `web/index.html` in a browser. It works straight from disk. The data is loaded as a script (`data.js`) rather than JSON because browsers block `fetch()` on `file://` pages.

## What's on it

- **Team picker:** all 30 logos, split East/West. Picking a team filters everything to its games and repaints the page in its colors: the header, stripe, buttons and highlights. The header shows the team's record for the season.
- **Filters** (season and game type) apply to everything below them. They're stored in the URL along with the team, e.g. `index.html?season=all&team=BOS&games=final`.
- **Tiles:** my log loss, the market's, the gap, average distance from the market spread, and how often my side covered the market spread.
- **Log loss by season:** my model vs. the market. Hover, or focus the chart and use the arrow keys, to read each season.
- **Calibration:** predicted vs. actual home-win rate in 10-point buckets. For one team in one season (82 games) there are too few games per bucket, so it uses that team's games from every season and says so.
- **Where my line misses:** spread error by situation (end of season, back-to-backs, big favorites).
- **Games:** every game with both lines, the result, and which line came closer. Sortable and paged.

Every number is computed in the browser from the per-game rows. They match the Python output: for example, pooled log loss is 0.6138 for my model and 0.5939 for the market.

Charts use the first two slots of a colorblind-safe palette (blue = my model, orange = the market), with light and dark themes. Each chart has a table view. Team colors change only the page around the data, never the chart series, so blue always means my model. The accent is the first team color with at least 3:1 contrast against the background, which matters for teams like the Nets and Spurs.

Team colors live in `teams.js`. Team names and NBA ids come from `nba_api` through `data.js`. Logos load from the NBA's CDN (`cdn.nba.com/logos/nba/<id>/global/L/logo.svg`). With no network, a monogram in the team's colors takes their place.

## Hosting on GitHub Pages

The page uses only relative paths, so GitHub Pages can serve it as is. Use Settings → Pages → Deploy from a branch → `main`, folder `/ (root)`. It will be at `https://<user>.github.io/nba-sportsbet/web/`.

Team names and logos are NBA trademarks. The page links to the logos rather than copying them, and its footer says the project isn't affiliated with the NBA. That's the usual setup for a fan or portfolio project, but it's your call before you make the page public.

`web/data.js` is committed so the page works on Pages without running the pipeline. It contains betting lines derived from the Kaggle "NBA Betting Data" dataset, credited in the page footer. Re-run `python -m nbabet.export_web` and commit it again after the model changes.
