# web (planned)

A static page, hosted on GitHub Pages, that reads a JSON export from the Python pipeline. No server needed.

- **Summary tiles:** model log loss, market log loss, games, and how often the model was closer to the result
- **Per-game table:** date, matchup, model P(home), model line (American odds), market line, gap, result, and later an injuries column filled by the LLM agent
- **Calibration chart:** predicted win % vs. actual, for the model and the market

Work on it starts after the Elo model (step 2) exists.
