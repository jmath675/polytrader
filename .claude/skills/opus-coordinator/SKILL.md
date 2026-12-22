---
name: opus-coordinator
description: Subagent brief template and the for/against debate for real-money decisions. Use only when you are about to spawn a subagent or run a debate. Everyday rules are in CLAUDE.md.
---

# Subagents

`CLAUDE.md` says when to use one. Haiku for lookups and logs, Sonnet for code and arguments. You review and decide.

## Brief template
Fill in every line and paste nothing else. The subagent gets `CLAUDE.md` but none of this thread, so paste the
`STATE.md` lines and `ideas.csv` rows it needs instead of sending it to read them.

```
Goal: <one sentence>
Files: <exact paths, and line ranges if known>
Already known: <facts and rejected ideas it would otherwise re-derive, 5 lines at most>
Don't: read other files, download data, write docs, print more than 10 lines.
Done when: <check that proves it>
Reply: the answer first, then evidence as file:line or bets + ROI. 150 words at most. No process, no pasted output.
```

## Debate (real-money decisions only)
If one query answers it, run the query instead.
1. Write the exact question, the data files, and what counts as evidence.
2. Spawn two Sonnet subagents in parallel with the brief above, one **FOR** and one **AGAINST**. Every number needs its
   file and sample size.
3. Check both for small samples, look-ahead, survivorship, missing fees or slippage, and cherry-picked windows.
4. Give Josh the verdict and the strongest point on each side. If one hole could flip it, run one more round on that hole.
5. Add one row to `ideas.csv`.
