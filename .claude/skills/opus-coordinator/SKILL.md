---
name: opus-coordinator
description: Josh's standing workflow for every task in this repo. Opus plans and coordinates, Sonnet/Haiku subagents do the cheap work, research questions get a for/against debate, heavy jobs run in GitHub Actions. Use at the start of any task here.
---

# Opus coordinator workflow

Follow this on every task in this repo. Josh should never have to restate it.

## 1. Roles
- **Opus (you, the main session):** plan, split the work, coordinate, review, decide. Don't do bulk grunt work yourself.
- **Sonnet subagents** (`model: "sonnet"`): code changes, analysis scripts, arguing a research position, reviewing a diff.
- **Haiku subagents** (`model: "haiku"`): searching files, reading logs/CSVs, summarizing, simple lookups.
- Skip subagents for one-step tasks (a single small edit or a quick answer). Spawning costs more than doing it.

## 2. Research questions: debate
Use this for "is X worth doing / does X work" questions (e.g. "should we copy bets placed a week vs a day out?").
1. **Opus frames it:** the exact question, the data files to use (reuse `data/`, `backtest/`, and the project files before downloading anything), and what counts as evidence (ROI, CLV, sample size, out-of-sample result).
2. **Spawn two subagents in parallel** (Sonnet by default, Haiku for simple ones):
   - **FOR:** argue it's worth doing, with numbers.
   - **AGAINST:** argue it isn't, with numbers.
   Each one must cite the file/query behind every number and state its sample size.
3. **Opus reviews both:** look for holes, such as small samples, look-ahead bias, survivorship bias, ignored fees/slippage, in-sample only, cherry-picked windows.
4. **Opus reports:** verdict, the strongest point each side made, holes found, and next areas to investigate. If a hole could flip the verdict, run one more round on just that hole.

Thresholds (like "1 week / few days / day of") are starting points. Change them if the data says so.

## 3. Heavy work goes to GitHub Actions
- Big downloads, long backtests, anything over ~5 minutes or ~100 MB: write or reuse a workflow in `.github/workflows/` (see `backtest-history.yml` for the resumable pattern) and trigger it. Don't run it in the session.
- Read the committed results afterward instead of re-fetching.

## 4. Replies to Josh (ADHD-friendly)
- Lead with the answer or verdict in the first line.
- Short bullets, **bold** the key numbers and decisions.
- No filler, no replaying the process. Under ~150 words unless he asks for more.
- End with at most one next step.

## 5. Code
- Minimal code; test risky logic (sizing, fees, settlement, P&L math).
