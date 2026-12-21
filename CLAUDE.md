# CLAUDE.md

**Always follow `.claude/skills/opus-coordinator/SKILL.md`** for every task in this repo:
Opus coordinates, Sonnet/Haiku subagents do the work, research questions get a for/against debate,
heavy jobs run in GitHub Actions, replies are short and ADHD-friendly.
Also use `save-tokens` on every task; `run-backtest` and `podcast-picks` for those jobs.

See `README.md` for how the bot works and `GO_LIVE.md` before touching the real-money path.

Guardrails in `.claude/`: hooks block writes to `state/live/` and setting the live switch, ask before edits to
`config.REAL`, and auto-run `tools/test_*.py` after money/backtest edits. Use the `money-path-reviewer`
subagent on any diff that touches the money path.
