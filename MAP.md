# Repo map
Find the row for your task and open only those files. Current state: `STATE.md`. Diagram: `README.md`.

**Two halves, kept apart:** bet following = `polytrader/` + `backtest/`; sports modeling = `models/`. Code both need goes in `shared/`, which imports from neither.

| Task | Files |
|---|---|
| Live loop: see trades, copy, settle | `polytrader/run.py`, `live.py`, `fills.py`, `us_prices.py` |
| Shared: Polymarket calls, US market matching, fee | `shared/api.py`, `us.py`, `__init__.py` |
| Real orders and limits | `polytrader/live_orders.py`, `config.py` (`REAL`), spec in `GO_LIVE.md` |
| Which traders and books | `polytrader/config.py` (`BOOKS`, `LIVE_BOOKS`), `scout.py`, `trust.py`, `conviction.py`, `sectors.py` |
| Dashboard | `polytrader/dashboard.py`, `dashboard_template.html`. Traders tab: `polytrader/trader_bets.py`; Extended tab: `backtest/extended.py`. `trader-bets.yml` runs both daily into the `trader-bets` branch |
| Who the bot may copy | `backtest/records.py` writes `state/records.json` |
| Betting ideas and their tests | `backtest/ideas/`, `live_test.py`, `engine.py`; skill `run-backtest` |
| **Model results, ranked** | `results.csv`: CBB, NHL and tennis at Polymarket US prices with the API fee, one row a test, edited in place |
| Kalshi's May-June 2026 ATP spreads (background only) | `data/tennis/kalshi_prices.csv.gz`, scored by `python models/tennis/model.py kalshi` |
| CBB paper test (frozen) | `models/cbb/paper.py`, bets and results in `data/cbb/paper_bets.csv` |
| Score a model at Polymarket US prices | `models/polymarket.py` (CBB, NHL); prices in `data/nhl/us_prices.csv.gz`, `data/cbb/us_prices_2026.csv.gz` (last season), `data/cbb/us_prices/` |
| Model paper bets | `models/model_bets.py` (hourly, `model-bets.yml`) |
| NFL model | `models/nfl/predict.py`, `stakes.py` (locked playoff seeds) |
| NFL model with no betting lines | `models/nfl/independent.py` -> `state/nfl_independent.csv` (`nfl-independent.yml`); saved inputs `ir`, `salaries` in `data/nfl/`; 2026 opening and closing spreads in `open_lines.csv` |
| CBB model | `models/cbb/v4.py` (spreads, totals: `data/cbb/model_lines.csv`, `model_picks.csv`), `props.py` (player props: `prop_picks.csv`), `v3.py` (behind the paper bets), `README.md` |
| NHL model | `models/nhl/model.py` (moneyline, puck line, totals), `data.py` (joins lines, expected goals); data by `models/history.py` (`sports-history.yml`) |
| Tennis game spreads | `models/tennis/model.py`; Polymarket US prices Jul-Nov 2026 in `data/tennis/us_prices.csv.gz`, sportsbook odds, surface and scores since 2021 in `pinnacle.csv.gz` (Valuebetennis, CC BY 4.0) |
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

## Copy-trading test data
All in `backtest/`, committed to git, so nothing here expires. One row = a trader's first buy of an outcome, before the game, 15-85c.
**A trader + sport is in a file only if it ever reaches 50 bets in 120 days, so read it with `engine.read_copies` (fixes prices saved too early) and use `engine.known_since` to drop bets and records from before that.**

| File (`.csv.gz`) | Covers | Known problems |
|---|---|---|
| `us_copies_wide` | **Main set.** Nov 1 2025 - Dec 21 2026, topped up Tuesdays, 2,477 traders, Polymarket US asks 30s and 60s later. `us_opp30` = the other side's ask at 30s, `us_before` / `us_5m` = our side 60s before and 5 min after | `clv_c` = closing mid minus our ask, in cents, on 99% of rows. No bet sizes. Keep `n120` <= 6000 |
| `us_copies_intl` | Sep 30 2024 - Oct 31 2025, 218k copies, 914 traders | Trader's own price, not a US ask. No closing prices or bet sizes |
| `us_copies` | Main set's dates, 264k copies | Misses newer traders |
| `us_copies_leans` | Main set plus specialists, 354k copies | No closing prices. Before May 21 its US price can be from before the bet |
| `copy_sizes`, `copy_sizes_picked` | First-30s stake: 191 traders since Sep 2025; 129 traders, Aug 2024 - Dec 2026 | Join on trader, ts, price; drop repeated keys |
| `us_copies_named` | 25k bets of 14 hand-picked traders | Picked after seeing results |
| `resting_bets`, `resting_fills` | 17,780 bets, and when a resting order on each would have filled | `queue` = fills once 1,000 contracts trade at our price, a guess at our place in line. Same early-price problem before May 21 |
| `copy_wallets` | 10-character trader id to full wallet, for new API pulls | |

- **Fake or thin prices:** an ask 5c+ under the bettor's price is usually an empty book. Displayed Polymarket US prices can be 0.01-share orders; `data/nfl/real_books.csv` has real sizes.
- Saved international CBB spread lines leak results: don't use them as prices.
- **Every trade on Polymarket US:** daily files since Oct 29 2025 (54 GB) at `www.polymarketexchange.com/files/time-and-sales/`: time, market, price, size, no buyer or seller. Read them in a job, as `resting-orders.yml` does.
- **Add new bets:** run `backtest-history.yml` with `wide=add`. It re-reads the last 4 months of trader lists but only prices bets not saved yet, then commits.

Workflows are in `.github/workflows/`, named after the job.
