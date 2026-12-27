---
name: run-backtest
description: How to try a betting idea on old bets and test it on new ones, and how to refresh the data. Use for any "does X work / should we copy Y" question, new rule, or data refresh.
---

# Testing an idea

1. **Try it:** copy `backtest/ideas/_template.py` to `backtest/ideas/<id>.py` and run `python -m backtest.live_test --old <id>`.
   This uses old bets, so it only tells you if the idea is worth a slot. Count how many versions you try and tell Josh.
2. **Start the test:** set `WRITTEN` to today and merge the file. Never edit it after that. 3 ideas at most; Josh picks which one to replace.
3. **Read it:** `backtest-history.yml` adds new bets every Tuesday and updates `ideas.csv`. `waiting` = not enough bets yet.
   `failed` at 100 bets = clearly losing, at 300 = not clearly above the closing price. `passed` = tell Josh; real money needs their OK.

A good rule makes 10+ bets a week, or 300 bets takes over half a year.

## Watch for
- Using a result before the game ended, or a bettor before they had a record (`known`).
- A price we couldn't get: the bot buys 1.5-5 minutes after the bettor, so the default is the 5-minute price.
- Data traps: `MAP.md`, "Copy-trading test data".

## Other jobs
- **Engine change:** `python3 tools/test_backtest.py`.
- **Refresh the data now:** `backtest-history.yml` with `wide=add` (new bets only). A full rebuild (`wide=1`) takes hours and resumes by itself.
