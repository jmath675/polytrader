from backtest.engine import bar
from backtest.ideas import idea

IDEA = idea("clv_pairs_check", "2026-12-23", "The live rule on the nightly tester, now with closing prices (120 days, 50+ copies, > 5%, top 5)", "queued",
            "Dec 23 audit: past returns do not predict (no_skill_check). Pass = lo90 above 0 and above 0 if the closing price is right",
            select=bar(50, 0.05, top=5, rank="shrunk"), look=120, by=["trader", "sport"])
