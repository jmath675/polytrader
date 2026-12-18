---
name: save-tokens
description: Hard rules to keep token and credit use as low as possible in this repo. Use on every task, alongside opus-coordinator (which decides strategy; this decides how lean to work).
---

# Save tokens

`opus-coordinator` = **what** to do and who does it. This skill = **how cheaply**.

## Reading
- **Never `cat` or Read a big file.** Use `head`, `wc -l`, `grep -n`, `sed -n 'A,Bp'`, or a one-line pandas summary.
- CSVs: print shape, columns and 5 rows. Aggregate in code, print only the answer.
- Read only the lines you'll change. Don't re-read a file you just edited.
- Search with one `grep -rn` across the repo before opening files.

## Reuse before fetching
1. Answers already written: `backtest/RESULTS.md`, `state/trends.md`, `reports/`, project files `polymarket/PROJECT_STATE.md`, `RESEARCH_LOG.md`, `STRATEGY_SUMMARY.md`.
2. Saved data: `backtest/*.csv.gz`, `state/`, project files `polymarket/data/` and `polymarket/cache/http.sqlite`.
3. Only then fetch, and anything heavy goes to GitHub Actions.

## Commands
- Pipe output through `tail -20` / `head -20` / `grep`. Use `-q` / `--quiet` flags.
- Batch independent commands into one call.
- Don't re-run passing tests when nothing changed. After a failure, re-run only the failing test.
- No polling or `sleep` loops. Let a workflow or PR event wake you.

## Subagents
- Spawn one only when it saves context (big search, long log). One-step jobs: do it yourself.
- Haiku for lookups, Sonnet for code. Tell it to return **only the answer**, under 150 words.

## Output
- Code: smallest diff that works. No rewrites, no new files when an edit will do.
- Replies: answer first, bullets, under ~150 words. No recap of the process.
- One thread per topic; resolve it when done.
