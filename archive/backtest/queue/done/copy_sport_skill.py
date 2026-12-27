"""Bet only sports where the trader's 60-day return, pulled toward their own overall return by 100 bets, beats 5%.
PASS = +2 points or more over the live rule (+5.5%), 90% range above zero, recent half positive, total profit not lower. Set before the run."""
from backtest.engine import DAY, bar, both
from backtest.ideas import SKIP15, idea


def good_sport(b, e):
    t0 = b.ts.min(); p = e[(e.settled < t0) & (e.ts >= t0 - 60 * DAY) & e.trader.isin(b.trader)]
    a, s = p.groupby("trader").roi.agg(["sum", "size"]), p.groupby(["trader", "sport"]).roi.agg(["sum", "size"])
    m = b.trader.map(a["sum"] / (a["size"] + 100)).fillna(0).values
    s = s.reindex(b.set_index(["trader", "sport"]).index).fillna(0)
    return (s["sum"].values + 100 * m) / (s["size"].values + 100) > 0.05


IDEA = idea("copy_sport_skill", "2026-12-22", "Top 10 traders, only sports where their shrunk return beats 5%", "queued", "overnight round 2",
            select=bar(50, 0.10, top=10, rank="shrunk"), bet=both(SKIP15, good_sport))
