# Repo map
Find the row for your task and open only those files. Past tests: `ideas.csv`. Current state: `STATE.md`. Diagram: `README.md`.

**Two halves, kept apart:** bet following = `polytrader/` + `backtest/`; sports modeling = `models/`. Code both need goes in `shared/`, which imports from neither.

| Task | Files |
|---|---|
| Live loop: see trades, copy, settle | `polytrader/run.py`, `live.py`, `fills.py`, `us_prices.py` |
| Shared: Polymarket calls, US market matching, fee | `shared/api.py`, `us.py`, `__init__.py` |
| Real orders and limits | `polytrader/live_orders.py`, `config.py` (`REAL`), spec in `GO_LIVE.md` |
| Which traders and books | `polytrader/scout.py`, `pick.py`, `config.py` (`BOOKS`, `LIVE_BOOKS`), `trust.py`, `conviction.py`, `sectors.py` |
| Dashboard | `polytrader/dashboard.py`, `dashboard_template.html`. Traders tab: `polytrader/trader_bets.py`; Extended tab: `backtest/extended.py`. `trader-bets.yml` runs both daily into the `trader-bets` branch |
| Copy-rule backtests | `backtest/queue/` (new ideas), `nightly.py`, `engine.py`, `ideas.py` (older ideas), data `us_copies.csv.gz` |
| Model tests, one sport | `models/{nfl,cbb,nba}/tests/<name>.py`, run from the repo root |
| Model tests, several sports | `models/tests/`: `all_in`, `confidence`, `multi_source`, `price_moves`, `round3` |
| Copy-trading side studies | `backtest/<name>.py`: `slices`, `sectors`, `cashout`, `trader_scope` |
| Model paper bets | `models/model_bets.py` (hourly, `model-bets.yml`) |
| NFL model | `models/nfl/predict.py`, `stakes.py` (locked playoff seeds) |
| CBB model | `models/cbb/v3.py` (daily model), `README.md` |
| NBA model | `models/nba/pull.py`, `predict.py` |
| Podcasts, experts | skill `podcast-picks` |
| Tests | `tools/test_*.py` |

| Saved data (don't re-download) | Where |
|---|---|
| Bot state, written by Actions | `state/` |
| Game history | NFL 1999+ `data/nfl/`, CBB 2003+ `data/cbb/hist_*`, NBA 2015+ `data/nba/` (built by `models/{nfl,cbb}/history.py`, `models/nba/pull.py`) |
| Polymarket US prices, daily | `data/{nfl,cbb,nba}/us_prices/` (NFL covers every market of each 2026 game) |
| Real order books (created by the first job run) | `data/nfl/real_books.csv`, `data/nba/books.csv` |
| Sportsbook line moves, daily | `data/odds/` (CBB, NFL) |
| Older pulls | project files `polymarket/data/` |

Workflows are in `.github/workflows/`, named after the job.
