# Repo map

**Looking for a past test?** Search [`ideas.csv`](ideas.csv): one row per idea ever tested. Chart: [`backtest/RESULTS.svg`](backtest/RESULTS.svg). Where things stand: [`STATE.md`](STATE.md).

```mermaid
flowchart LR
  subgraph Actions["GitHub Actions (.github/workflows)"]
    run[run.yml<br/>hourly loop]
    pick[pick.yml<br/>Mon]
    pod[podcast / favorites.yml]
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
    api[api.py + us_prices.py]
  end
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
  mb[model-bets.yml<br/>hourly] --> mbp[model_bets.py<br/>CBB + NFL paper picks] --> state
  runpy --> state[(state/)]
```

| Folder | What's in it |
|---|---|
| `polytrader/` | The bot: watch traders, paper/real copy, books, dashboard |
| `backtest/` | Test suite: `queue/` for new ideas, `nightly.py`, `engine.py`, `ideas.py` (older ideas), side studies (`slices.py`, `nfl_trends.py`, `nfl_spots.py`, `nfl_angles.py`, `nfl_halves.py`, `nfl_challenge.py`, `price_moves.py`, `line_indicators.py`, `all_in.py`, `trust_nfl.py`) |
| `models/` | `nba/pull.py` saves NBA data and Polymarket US prices, `nba/predict.py` writes `state/nba_preds.csv`; `odds.py` saves sportsbook line moves daily to `data/odds/`; `cbb/` and `nfl/` ratings models. `nfl/predict.py` writes expected spreads and totals to `state/nfl_preds.csv`; `nfl/stakes.py` finds teams with a locked playoff seed; `nfl/us_prices.py` saves Polymarket US prices for every NFL market; `nfl/real_books.py` saves real order books of thin NFL markets; `cbb/v3.py` is the daily CBB model; `cbb/us_prices.py` saves Polymarket US prices for CBB games; `*/history.py` build the old-season tables (NFL 1999+, CBB 2003+) in `data/` |
| `tools/` | One-off research + podcast/LLM pipeline, and the `test_*.py` checks |
| `state/` | Live bot state: fills, portfolio, scout picks (written by Actions) |
| `.claude/skills/` | Task guides: `run-backtest`, `podcast-picks`, `opus-coordinator` (subagents). Rules for every task: `CLAUDE.md` |
