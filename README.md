# polytrader

Copies the trades of consistently profitable Polymarket traders on Polymarket US, on paper and with real money
([GO_LIVE.md](GO_LIVE.md)). **Current strategy and live settings: [STATE.md](STATE.md).** The trader rule and books below include older research books.

## How it works

| Job | Schedule | What it does |
|---|---|---|
| `weekly-trader-pick` | Mondays 12:00 UTC | Scores the top 300 traders on the weekly and monthly leaderboards over the last 45 days and writes `state/watchlist.json` |
| `sandbox-cycle` | starts hourly, then cycles back to back (~30-40s apart) | Reads new trades from watched wallets and paper-copies them (see below). Commits `state/` |
| metrics dashboard | every ~30 min, inside `sandbox-cycle` | `polytrader/dashboard.py` builds one HTML page (daily/weekly/monthly P&L, ROI, win rate, fill rate, CLV, per-book and per-trader tables) and force-pushes it to the `gh-pages` branch. Turn on GitHub Pages for that branch to view it at https://jmath675.github.io/polytrader/ |

**Trader rule** (it held up in a walk-forward backtest; see the research log): over 45 days a trader needs
≥20 settled bets, ≤30 bets/day, ≥70% profitable weeks, >3% return on cost, and no single bet
supplying more than half their profit. Unredeemed losing bets on ended markets count as losses.

**Copy rules:**
- We copy only the first entry into a market, and only when it's priced 15 to 85c.
- We buy by walking the **live order book** and never pay more than the trader's price + 2c. If nothing is available within that range, the trade is logged as a SKIP.
- We charge the market's real taker fee: `rate × p × (1-p)` per share.
- **When the trader sells, we sell the same fraction** into the live bids.
- Resolved markets settle at $1 or $0.
- Each copy records whether the event is also listed on **Polymarket US**, and at what price.

**Books** (`polytrader/config.py`), each with $10,000 of paper money:
- `consistent`: $100 per bet. Buys at market from the top-20 watchlist (taker fee, up to +2c). This is the control.
- `consistent_limit`: the same traders, but places a **limit buy at the trader's own price** (maker: no fee, no slippage). It fills only if someone trades at or below that price within 30 minutes; otherwise it's logged as a SKIP.
- `nonsports_limit`: up to 50 passing traders, but only **non-sports markets ending more than 7 days out**. Uses limit orders.
- `homerunhazard`: $10 per bet, HomeRunHazard only, at market (for comparison).
- `millionaires`: $10 per bet, 6 traders with $1M+ all-time profit, whose pre-game, one-sided entries beat copying costs out of sample (Dec 1 study). Skips in-game bets and markets where the trader already holds the other side.
- `monthly_picks`: $10 per bet, 7 traders from the Dec 1 monthly-board scan (mostly politics/elections and college football), same filters as millionaires. A tryout pool before promoting anyone into millionaires.
- `tryout`: $10 per bet, filled automatically by the weekly scout (`polytrader/scout.py`, `state/scout.json`): traders whose past 60-day copyable return on real prices is above 30%. After 30+ settled bets at +3% or better here, a trader is promoted into `millionaires`; at -10% or worse after 20 bets, dropped.
- `millionaires_limit`, `tryout_limit`: same traders, but post a limit order at the trader's price (no taker fee; 30-min expiry). Fills are judged on the international trade tape, so they are optimistic.
- `millionaires_usgate`, `tryout_usgate`, `hrh_usgate`: buy only when the Polymarket US ask is at or below the trader's price, at that US price.

Why the limit-order books: a rolling 16-week backtest found that picked traders keep a real but small edge (+2 to 5% per bet). Buying at market costs about 6 to 7% (slippage plus taker fee), which wipes it out. The limit books test whether copying at their price, with no fee, keeps the edge, and how often those orders actually fill.

## Sectors (Dec 20)
Every bet gets a sector: sport x bet type x side, e.g. `nba under`, `nfl spread fav`, `cbb ml dog`, `nba prop`, `crypto`
(`polytrader/sectors.py`). The dashboard's **Sectors** tab shows paper and backtest ROI per sector with a checkbox each;
saving runs the **set-sectors** workflow, which writes `state/sectors.json`, and the sandbox skips new buys in sectors
that are off (logged as `SKIP sector off: ...`). `python -m backtest.sectors` writes `backtest/sectors_results.csv`.

## Early cash-outs (Dec 21, research only)
The API can sell a position any time (it already mirrors trader sells). `polytrader/cashout.py` sells nothing: each full
cycle it reads the US best bid for every open bet in the live books and the real book, and at settlement writes a row
to `state/cashout.csv` with the lowest/highest bid and what selling at the first touch of 5/10/15/20/30c would have
changed vs holding (`saved_X`, after the fee, limited to the shares bid). The **cashout-backtest** workflow runs
`backtest/cashout.py` on all settled US-gated copies (traded prices, so optimistic) and commits `backtest/cashout_results.csv`.

## Polymarket US terms

All books copy only bets whose market is also listed on Polymarket US and pay the US API taker fee (0.0695 × price × (1 − price), every market). See `US_MODE` in `polytrader/config.py`.

## Backtest suite (`backtest/`)
`ideas.csv` has one row per idea ever tested: idea, result, verdict, date. To test a new one, add a rule file to
`backtest/queue/` (copy `_template.py`). The **nightly-ideas** workflow runs everything queued on one load of the data
and adds the rows. The test is a weekly walk-forward on real Polymarket US asks 30s after the trader, with the live
price gate and the US API taker fee (`backtest/us_copies.csv.gz`, 13 months).

`python -m backtest` re-runs the older ideas in `backtest/ideas.py` and writes `backtest/results.csv` and the chart
`RESULTS.svg`. `python3 tools/test_backtest.py` checks the engine (fee, gate, no look-ahead). To rebuild the data from
Nov 2025, run the **backtest-history** workflow. It takes hours, resumes by itself, and commits the data and results.

## Diagram
```mermaid
flowchart LR
  subgraph Actions["GitHub Actions (.github/workflows)"]
    run[run.yml<br/>hourly loop]
    pick[pick.yml<br/>Mon]
    pod[podcast.yml]
    hist[backtest-history.yml]
    nightly[ideas.yml<br/>nightly]
  end
  subgraph Bot["polytrader/ (live bot)"]
    runpy[run.py] --> live[live.py<br/>see trades ~1s]
    runpy --> scout[scout.py<br/>find traders]
    runpy --> fills[fills.py<br/>paper fills]
    runpy --> lo[live_orders.py<br/>real money, see GO_LIVE.md]
    runpy --> dash[dashboard.py]
    fills --> conv[conviction / conflict / pauses]
    up[us_prices.py]
  end
  subgraph Shared["shared/ (both sides)"]
    api[api.py<br/>Polymarket calls] --> us[us.py<br/>US market matching]
  end
  us --> runpy
  us --> mbp
  subgraph Test["backtest/ (research)"]
    q[queue/<br/>new ideas] --> night[nightly.py] --> led[(ideas.csv)]
    night --> eng[engine.py]
    ideas[ideas.py<br/>older ideas] --> eng --> res[results.csv + RESULTS.svg]
    ph[pull_history.py] --> data[(us_copies.csv.gz)] --> eng
  end
  run --> runpy
  pick --> pk[pick.py]
  pod --> tools[tools/podcast.py] --> exp[experts.py]
  hist --> ph
  nightly --> night
  mb[model-bets.yml<br/>hourly] --> mbp[models/model_bets.py<br/>CBB + NFL paper picks] --> state
  runpy --> state[(state/)]
```

## Files
- `state/portfolio.json`: cash, open positions and realized P&L per book.
- `state/fills/YYYY-MM-DD.csv`: every paper BUY / SELL / SETTLE / SKIP, with prices, fees and the US match, one file per UTC day (older rows in `state/fills_archive/`). Read them all with `polytrader.fills.rows()`.
- `state/watchlist.json`: the current traders and their stats.

## Setup
1. Repo → Settings → Actions → General → Workflow permissions: **Read and write**.
2. Actions tab → run **weekly-trader-pick** once by hand, then **sandbox-cycle** starts copying.

Run locally: `pip install -r requirements.txt && python -m polytrader.pick && python -m polytrader.run`
