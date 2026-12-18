---
name: run-backtest
description: How to test a strategy idea with the backtest suite and when to push it to GitHub Actions. Use for any "does X work / should we copy Y" question, new rule, or backtest re-run.
---

# Running a backtest

## 0. Check it hasn't been done
- `backtest/RESULTS.md` and `backtest/ideas.py`: every idea we've tested, with its result. If it's there, **report that result, don't re-run.**
- Project files `polymarket/RESEARCH_LOG.md` and `STRATEGY_SUMMARY.md`: older research.

## 1. Small test (in session, ~30s)
1. Add one `idea(...)` line to `backtest/ideas.py` (id, date, what, status `research`, source, `select=`, optional `bet=`/`delay=`).
2. `python -m backtest --only <id>` (add `live_50_10,everyone` to compare against live and baseline).
3. Engine change? `python3 tools/test_backtest.py` (fee, gate, no look-ahead).

Data: `backtest/us_copies.csv.gz` (US pool, real US asks 30s after the trader, US taker fee `0.0695·p·(1-p)`, skip last 15 min).

## 2. Heavy test (GitHub Actions)
Anything over ~5 min or ~100 MB of download:
- Rebuild data: `backtest-history.yml` (input `since`). Resumes itself across runs, commits data + `RESULTS.md`.
- New heavy job: copy that workflow's cache + re-dispatch pattern.
- Trigger: `gh api -X POST repos/jmath675/polytrader/actions/workflows/<file>/dispatches -f ref=main -f 'inputs[since]=2025-11-01'`
- Then end the turn. Read the committed result later, don't poll.

## 3. Reading results honestly
- Set the minimum edge **before** running. Report ROI with its range, bet count, and weeks green.
- Out-of-sample only. No sweeps of 20 thresholds to find a winner (~5% look good by luck).
- Watch for: tiny samples, look-ahead, survivorship, missing fees/slippage, postponed games.
- Real-money decision? Use the for/against debate in `opus-coordinator`.

## 4. Record it
Keep the `idea(...)` line with its `status` (`research`, `rejected`, `live`) and `prior` result, so nobody re-tests it.
