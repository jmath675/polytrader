from backtest.engine import bar, both
from backtest.ideas import SKIP15, idea

IDEA = idea("price_drop_pairs", "2026-12-25", "Live rule pairs, only when the Polymarket US price fell 1c+ in the 90 seconds around the trader's bet", "queued",
            "Buying after a drop on Polymarket US gets under the price the trader saw. Pass = lo90 above 0, recent half above 0, above 0 if the closing price is right",
            select=bar(50, 0.05, top=5, rank="shrunk"), look=120, by=["trader", "sport"],
            bet=both(SKIP15, lambda b, e: b.us_before - b.us_ask30 >= 0.01))
