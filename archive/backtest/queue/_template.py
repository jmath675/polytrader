"""Copy to backtest/queue/<id>.py and edit. The nightly job runs it and adds one row to ideas.csv.
Pieces you can use: bar, min_minutes_before, price_band, last_k_pause, both (backtest/engine.py)."""
from backtest.engine import both, price_band
from backtest.ideas import LIVE, SKIP15, idea

IDEA = idea("live_40_60c", "2026-12-21", "Live traders, only 40-60c entries", "queued", "why you think it works, minimum edge",
            select=LIVE,                                # which traders to copy each week
            bet=both(SKIP15, price_band(0.40, 0.60)))   # which of their bets
