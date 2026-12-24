# polytrader

Two halves: **bet following** (`polytrader/`, `backtest/`) and **sports modeling** (`models/`), with shared code in `shared/`.
Bet following copies profitable Polymarket traders on Polymarket US. **Real copying is off since Dec 24 (paper only); open real bets still run.**

**Subagents:** your brief is your context. Skip the start, end and reply steps below, and open only the files it names.

## Start of a thread
1. Read `STATE.md` (one page: where things stand).
2. Testing an idea? `grep -i <word> ideas.csv` first. If it's there, report that row and don't re-test. Rows are long,
   so list names with `cut -d: -f1 ideas.csv | grep -i <word>` when the word is broad (nfl, cbb).
3. Open anything else only when the task needs it: `MAP.md` (task to file, saved data), `README.md` (how the bot works),
   `GO_LIVE.md` (before touching real money).

## End of a thread
1. Edit `STATE.md` in your PR: change what moved, delete what's stale, keep it under 40 short lines.
   Test numbers go in `ideas.csv`, not here.
2. Tested something outside the nightly queue? Add one row to `ideas.csv`. Retested a strategy? Update its row in `strategies.csv` too.
3. Next phase or new topic: tell Josh to start a fresh thread. `STATE.md` is the handoff, so don't write another doc.

## Output
- **Print about 10 summary lines at most** from any script, log or CSV. Aggregate in code, or use `tail`/`head`/`grep`.
- **No research docs or reports.** A finding is one row in `ideas.csv`.
- Replies to Josh: answer first, short bullets, **bold** the key numbers, under 150 words, one next step at most.

## Testing ideas
- Replayable copy rule: add a file to `backtest/queue/` (see `run-backtest`). One nightly job tests everything queued
  on one load of the data and adds the rows to `ideas.csv`. Don't run it in the session.
- Set the minimum edge worth having before you test. About 5% of rules look good by luck.

## Saving tokens
- Never read a big file whole. `grep -n`, then read only the lines you need. Don't re-read a file you just edited.
- Reuse saved data (`backtest/*.csv.gz`, `state/`, project files `polymarket/data/`) before downloading.
- Over ~5 minutes or ~100 MB goes to a GitHub Actions job that commits a small summary file. End the turn and read
  that file later. Never poll or `sleep`.
- After a failed test, re-run only that test. Don't re-run passing tests when nothing changed.
- `main` gets a commit every few minutes: fetch with `--depth 1`, and avoid long `git log` or `git fetch` history.

## Subagents
- Do it yourself by default. Use them only for parallel, independent work, or to keep a big search out of this thread.
- Always use the brief in `.claude/skills/opus-coordinator/SKILL.md` (150-word reply cap).

## Code
- Smallest diff that works, no new file when an edit will do. Test risky logic (sizing, fees, settlement, P&L).

## Guardrails
- Hooks block writes to `state/live/` and setting the live switch, and ask before `config.REAL` edits.
- `tools/test_*.py` run by themselves after money or backtest edits.
- Any diff on the money path gets the `money-path-reviewer` subagent before merge.
