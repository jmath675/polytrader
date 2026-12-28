# State
_Updated 2026-12-28. Keep it under 15 lines. Clean start: Josh dropped every earlier strategy and lead._

- **Goal:** find Polymarket bettors worth following (or fading) and profit from it on Polymarket US.
- **What it costs:** fee `0.0695 x p x (1-p)`, about 1.7c on a 50c bet, plus half the gap between buy and sell prices. The bot buys as soon as it sees the bet (built Dec 28; check the real delay in the run logs, "handled ...s").
- **How we judge:** by the closing price, not profit. It takes hundreds of bets, profit takes thousands.
- **Ideas:** 3 at most, one file each in `backtest/ideas/`, scored Tuesdays on new bets only into `ideas.csv`. Three, written Dec 28: `top_record`, `early_bets`, `price_gap`.
- **Running:** the same three as paper books, $15 flat, one bet a game each (`BOOKS`). Who they copy: `state/records.json`, rebuilt Tuesdays. Old open bets settle. Podcast picks (`experts`) are on paper.
- **Real money is on since Dec 28** (`NEW_REAL_BUYS`), $15 flat, for the three books. Each stops at $300 down (`strategy_stop`); all orders stop if the last 20 buys fill 1c+ worse than expected. Open real bets still follow their trader's sells and settle. Limits and kill switch: `GO_LIVE.md`.
- **Sports models:** frozen, paper bets running (`state/model_summary.csv`). Decide in early February. Don't use NFL games from week 16 of 2026 on to build anything.
- **NFL models with no lines as inputs** (`models/nfl/independent.py` spreads, `totals.py`, `props.py`; no bets): tuned on even seasons 2000-2022 (props 2014-2022, passing yards from 2000). Odd-season test sets and 2026 through week 15 are used up: judge changes on games from week 17 of 2026 only.
  - Spreads: no edge at closing lines. Real but break-even lead: 5-6 days out, with the model 1.5+ points off, Polymarket US prices move about 1.2-2c its way by kickoff (2026, repeated on 2025 trades at +1.4 to +2.0c), about what the fee and price gap cost. Resting orders avoid the fee but fill mostly when the price moves against us. At 4+ points off, 6 days out, 2026 moves were 2.4c +- 1.0 more than the 1.7c fee, but that is 21 games and 2025 did not repeat it. Sportsbook "opens" in `open_lines.csv` are mostly preseason lines: beating them means nothing. `first_line` in `state/nfl_independent.csv` tracks it live.
  - Totals: no edge (50.1% of 637 on test, 44.7% of 85 in 2026). Props: chances are accurate. An hour before kickoff, overs with a 5c+ edge returned +9.1% +- 5.4% on 843 bets in 2026, paying 1c over the shown price; unders really cost about 4c more than shown, so skip them. Overs were split out after seeing results: check on week 17 on.
- **Data and its traps:** `MAP.md`, "Copy-trading test data".
