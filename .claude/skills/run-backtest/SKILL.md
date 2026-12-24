---
name: run-backtest
description: How to test a strategy idea through the nightly queue, and how to run a one-off or heavy backtest. Use for any "does X work / should we copy Y" question, new rule, or backtest re-run.
---

# Testing an idea

`grep -i <word> ideas.csv` first (see `CLAUDE.md`). Already there: report that row and stop.

## Normal route: the nightly queue
1. Copy `backtest/queue/_template.py` to `backtest/queue/<id>.py`. Set who to copy (`select`) and which bets (`bet`).
2. Merge it. The `nightly-ideas` job runs everything queued on one load of the data, adds one row per idea to
   `ideas.csv`, and moves the file to `backtest/queue/done/`.
3. Next thread: `tail -5 ideas.csv`.

Verdicts: `promising` = 90% range above zero and the recent half also positive. `rejected` = whole range below zero.
`unclear` = in between. `too few bets` = under 300. `error` = fix the file and move it back to `queue/`.

Need it today? Start the job by hand:
`gh api -X POST repos/jmath675/polytrader/actions/workflows/ideas.yml/dispatches -f ref=main`

## Other routes
- **Re-check a known idea:** `python -m backtest --only <id>,live_top5_shrunk` (~30s). Ids are in `backtest/ideas.py`.
- **Engine change:** `python3 tools/test_backtest.py` (fee, gate, no look-ahead).
- **Refresh the data:** `backtest-history.yml` with `wide=add` (new bets only). A full rebuild (`wide=1`) takes hours and resumes by itself.
- **Can't be replayed** (models, sizing, other data): write a script, copy the `backtest-history.yml` pattern if it's
  heavy, and add the `ideas.csv` row yourself.

Data: `backtest/us_copies_wide.csv.gz`, real US asks 30s after the trader, US taker fee `0.0695·p·(1-p)`. Every data file, its problems and
which tests already used it: `MAP.md`, "Copy-trading test data".

## Reading results
- Out of sample only, and no threshold sweeps.
- Check for tiny samples, look-ahead, survivorship, missing fees, postponed games.
- `promising` means paper-test it next. Real money needs Josh's OK (debate: `opus-coordinator`).
