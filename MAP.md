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
| Copy-rule backtests | `backtest/queue/` (new ideas), `nightly.py`, `engine.py`, `ideas.py` (older ideas), data: see "Copy-trading test data" below |
| Model tests, one sport | `models/{nfl,cbb,nba}/tests/<name>.py`, run from the repo root |
| Model tests, several sports | `models/tests/`: `all_in`, `confidence`, `multi_source`, `price_moves`, `round3` |
| Sector pause, paper track | `backtest/sector_pause.py` (weekly, `backtest-history.yml`), `state/sector_pause*.csv` |
| Copy-trading side studies | `backtest/<name>.py`: `slices`, `sectors`, `cashout`, `trader_scope`, `fade_losers` |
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

## Copy-trading test data
All in `backtest/`, committed to git, so nothing here expires. One row = a trader's first buy of an outcome, before the game, 15-85c.

| File (`.csv.gz`) | Covers | Known problems | Already used by |
|---|---|---|---|
| `us_copies_wide` | **Main set.** Nov 1 2025 - Dec 21 2026, 602k copies, 2,477 traders, Polymarket US asks 30s and 60s later. `us_opp30` = the other side's ask at 30s, `us_before` / `us_5m` = our side 60s before and 5 min after | `clv_c` = closing mid minus our ask, in cents, on 99% of rows. No bet sizes. Keep `n120` <= 6000 | Nearly every copy rule: **not unseen** |
| `us_copies_intl` | Sep 30 2024 - Oct 31 2025, 218k copies, 914 traders | Trader's own price, not a US ask. No closing prices or bet sizes | `unseen_data_check`, `unit_size`, `trader_size_groups`, `year_one_winners`, `fade_losers`: **seen by those rules and close variants** |
| `us_copies` | Main set's dates, 264k copies | Misses newer traders. Older tests only | Tests before Dec 23 |
| `us_copies_leans` | Main set plus specialists, 354k copies, already gated | No closing prices | `sector_leans_big_pool` |
| `copy_sizes`, `copy_sizes_picked` | First-30s stake: 191 traders since Sep 2025; the 129 traders the live-style rules picked, Aug 2024 - Dec 2026 | Join on trader, ts, price; drop repeated keys | `own_size_walkforward`; `trader_size_groups` |
| `us_copies_named` | 25k bets of HomeRunHazard and 13 other hand-picked traders, main set dates | Picked after seeing results. `hot` = HomeRunHazard was up $210k+ in 7 days | `retest.py` |
| `resting_bets`, `resting_fills` | 17,780 bets of the live rule, 300 random traders and the blank_page picks with their US market, and when a resting order on each would have filled | `queue` = fills once 1,000 contracts trade at our price, a guess at our place in line | `resting_orders`, `resting_orders_signal` |
| `esports_gap_bets.csv` | Every LoL / CS2 match since May 22 2026 where Polymarket US was 2-5c (rule 2) or 3-5c (rule 3) cheaper than an international $100+ buy, with our ask, close, result and contracts traded at our ask | Quotes, not fills | `esports_gap` |
| `copy_wallets` | 10-character trader id to full wallet, for new API pulls |  | |

- **What does a trader bet on, and does following or fading it pay:** `backtest/trader_rules.csv`, one row per trader + sport + bet (side or total), best rule fitted on their first 60% of bets.
  `rule_holds` = it still describes later bets. ROI columns are % after 1c + fee. `follow_pass` / `fade_pass` = +2% early and later, t 2, 30+ bets.
  **Luck alone gives about 7 follow and 6 fade passes in this file (it has 5 and 4)**, so a pass here is not a lead. Rebuild: project files `polymarket/reverse_engineer/`.
- **Has a strategy been retested, and its ROI:** `strategies.csv`. `python -m backtest.retest` (2 minutes) reruns every copy strategy on both sets and fills its rows; `wide=add` does it too. Model rows are filled by hand. `fade_*` columns = betting the other side of the same bets; `lean_*` rows = every bet on one lean.
- **Every trade on Polymarket US:** daily files since Oct 29 2025 (54 GB) at `www.polymarketexchange.com/files/time-and-sales/`: time, market, price, size, no buyer or seller. Read them in a job, as `resting-orders.yml` does.
- **Add new bets:** run `backtest-history.yml` with `wide=add`. It re-reads the last 4 months of trader lists but only prices bets not saved yet, then commits.
- **Unseen data:** main-set bets after Dec 21 2026. Write the rule and pass mark down first, then test it there once and add its id to "Already used by".
- **Test on the main set:** put a rule in `backtest/queue/` (skill `run-backtest`).
- **Test on the older set:** `BT_DATA=backtest/us_copies_intl.csv.gz python -m backtest.nightly` runs the whole queue and moves files to `done/`; copy a file back to `queue/` to run it on the main set too. A rule using `clv_c` can't run there.

Workflows are in `.github/workflows/`, named after the job.
