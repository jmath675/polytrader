# State
_Updated 2026-12-27. Keep it under 15 lines. Clean start: Josh dropped every earlier strategy and lead._

- **Goal:** find Polymarket bettors worth following (or fading) and profit from it on Polymarket US.
- **What it costs:** fee `0.0695 x p x (1-p)`, about 1.7c on a 50c bet, plus half the gap between buy and sell prices. The bot buys 1.5-5 minutes after the bettor.
- **How we judge:** by the closing price, not profit. It takes hundreds of bets, profit takes thousands.
- **Ideas:** 3 at most, one file each in `backtest/ideas/`, scored Tuesdays on new bets only into `ideas.csv`. None yet.
- **Running:** the bot settles old open bets and copies nobody (`BOOKS` in `config.py` is empty). Podcast picks (`experts`) are on paper.
- **Real money is off** (`NEW_REAL_BUYS`). Open real bets still follow their trader's sells and settle. Limits and kill switch: `GO_LIVE.md`.
- **Sports models:** frozen, paper bets running (`state/model_summary.csv`). Decide in early February. Don't use NFL games from week 16 of 2026 on to build anything.
- **Data and its traps:** `MAP.md`, "Copy-trading test data".
