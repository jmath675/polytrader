# State
_Updated 2026-12-28. Keep it under 15 lines. Clean start: Josh dropped every earlier strategy and lead._

- **Goal:** find Polymarket bettors worth following (or fading) and profit from it on Polymarket US.
- **What it costs:** fee `0.0695 x p x (1-p)`, about 1.7c on a 50c bet, plus half the gap between buy and sell prices. The bot buys as soon as it sees the bet (built Dec 28; check the real delay in the run logs, "handled ...s").
- **How we judge:** by the closing price, not profit. It takes hundreds of bets, profit takes thousands.
- **Ideas:** 3 at most, one file each in `backtest/ideas/`, scored Tuesdays on new bets only into `ideas.csv`. Three, written Dec 28: `top_record`, `early_bets`, `price_gap`.
- **Running:** the same three as paper books, $15 flat, one bet a game each (`BOOKS`). Who they copy: `state/records.json`, rebuilt Tuesdays. Old open bets settle. Podcast picks (`experts`) are on paper.
- **Real money is on since Dec 28** (`NEW_REAL_BUYS`), $15 flat, for the three books. Each stops at $300 down (`strategy_stop`); all orders stop if the last 20 buys fill 1c+ worse than expected. Open real bets still follow their trader's sells and settle. Limits and kill switch: `GO_LIVE.md`.
- **CBB lines and props:** `models/cbb/v4.py`, `props.py` (Dec 28). On seasons kept out of the fitting: spreads 1.5+ points off beat openers 56%, closes about 53% (break-even after vig); totals beat openers only; props +7% ROI this season. **Best picks (60%+ chance) beat openers 60.7% of 5,168, each season learned from earlier ones only.** The opener edge fades within hours, and **there is none at Polymarket US prices**: it needs a sportsbook. Picks are logged and graded in `data/cbb/model_picks.csv` and `prop_picks.csv`; no money uses them.
- **Sports models:** the older ones are frozen, paper bets running (`state/model_summary.csv`). Decide in early February. Don't use NFL games from week 16 of 2026 on to build anything. New `models/nfl/independent.py` (no lines as inputs, no bets, daily once merged): tuned on even seasons 2000-2022, then scored once on odd ones. Sides 1.5+ points off the closing line won 52.0% of 887 since 2010, 48.9% of 624 before; 3+ won 56.4% of 399 since 2010, an idea to check live, not proof. That test set is used up: judge changes on live games from week 17 of 2026 only.
- **Data and its traps:** `MAP.md`, "Copy-trading test data".
