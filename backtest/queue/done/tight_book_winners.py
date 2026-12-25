from backtest.engine import bar, both
from backtest.ideas import SKIP15, idea

IDEA = idea("tight_book_winners", "2026-12-25", "Every profitable trader + sport pair (50+ copies in 120 days), only when both sides together cost 100.5c or less", "queued",
            "Half the trading cost is the gap between the two sides; only just measurable (us_opp30). Pass = lo90 above 0, recent half above 0, above 0 if the closing price is right",
            select=bar(50, 0.0), look=120, by=["trader", "sport"],
            bet=both(SKIP15, lambda b, e: b.us_ask30 + b.us_opp30 <= 1.005))
