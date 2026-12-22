# web

A static page with my model's line next to the market's for every backtest game. It's plain HTML, CSS and JavaScript with no libraries and no build step.

```bash
python -m nbabet.backtest      # walk-forward predictions
python -m nbabet.lines         # probabilities -> spreads and moneylines
python -m nbabet.export_web    # writes web/data.js
```

Then open `web/index.html` in a browser. It works straight from disk. The data is loaded as a script (`data.js`) rather than JSON because browsers block `fetch()` on `file://` pages.

## What's on it

- **Filters** (season, team, game type) apply to everything below them. They're also stored in the URL, e.g. `index.html?season=all&team=BOS&games=final`.
- **Tiles:** my log loss, the market's, the gap, average distance from the market spread, and how often my side covered the market spread.
- **Log loss by season:** my model vs. the market. Hover, or focus the chart and use the arrow keys, to read each season.
- **Calibration:** predicted vs. actual home-win rate in 10-point buckets.
- **Where my line misses:** spread error by situation (end of season, back-to-backs, big favorites).
- **Games:** every game with both lines, the result, and which line came closer. Sortable and paged.

Every number is computed in the browser from the per-game rows. They match the Python output: for example, pooled log loss is 0.6138 for my model and 0.5939 for the market.

Charts use the first two slots of a colorblind-safe palette (blue = my model, orange = the market), with light and dark themes. Each chart has a table view.

## Hosting on GitHub Pages

The page uses only relative paths, so GitHub Pages can serve it as is. Use Settings → Pages → Deploy from a branch → `main`, folder `/ (root)`. It will be at `https://<user>.github.io/nba-sportsbet/web/`.

`web/data.js` is gitignored for now. The page needs it committed before it can work on Pages, but it contains betting lines derived from the Kaggle dataset, so check that dataset's license first.
