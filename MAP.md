# Repo map

**Looking for a past test?** Open [`backtest/RESULTS.md`](backtest/RESULTS.md): one line per idea ever tested, with result, status and where the write-up lives. Older write-ups: project file `polymarket/RESEARCH_LOG.md`.

```mermaid
flowchart LR
  subgraph Actions["GitHub Actions (.github/workflows)"]
    run[run.yml<br/>hourly loop]
    pick[pick.yml<br/>Mon]
    digest[digest.yml<br/>daily 8am PT]
    pod[podcast / favorites.yml]
    hist[backtest-history.yml]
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
    ideas[ideas.py<br/>every idea] --> eng[engine.py] --> res[RESULTS.md + RESULTS.svg]
    ph[pull_history.py] --> data[(us_copies.csv.gz)] --> eng
  end
  run --> runpy
  pick --> pk[pick.py]
  digest --> dg[digest.py] --> reports[(reports/)]
  pod --> tools[tools/podcast.py] --> exp[experts.py]
  hist --> ph
  runpy --> state[(state/)]
```

| Folder | What's in it |
|---|---|
| `polytrader/` | The bot: watch traders, paper/real copy, books, dashboard, digest |
| `backtest/` | Test suite: `ideas.py` registry, `engine.py`, `RESULTS.md` index, side studies (`slices.py`, `nfl_trends.py`, `trust_nfl.py`) |
| `tools/` | One-off research + podcast/LLM pipeline, and the `test_*.py` checks |
| `state/` | Live bot state: fills, portfolio, scout picks (written by Actions) |
| `reports/` | Daily digests |
| `.claude/skills/` | How Claude works here (`opus-coordinator`, `run-backtest`) |
