from backtest.engine import bar
from backtest.ideas import idea

IDEA = idea("clv_pairs_all", "2026-12-23", "Every trader + sport pair that beat the closing price by more than the fee over 120 days (50+ copies)", "queued",
            "Dec 23 audit: past returns do not predict (no_skill_check). Pass = lo90 above 0 and above 0 if the closing price is right",
            select=bar(50, net_clv=0), look=120, by=["trader", "sport"])
