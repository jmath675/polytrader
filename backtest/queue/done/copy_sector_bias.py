"""Skip sport x market types where the whole pool lost 2c+ a contract over 180 days (pulled to zero by 500 bets).
PASS = +2 points or more over the live rule (+5.5%), 90% range above zero, recent half positive, total profit not lower. Set before the run."""
from backtest.engine import DAY, bar, both
from backtest.ideas import SKIP15, idea


def fair_market(b, e):
    t0 = b.ts.min(); p = e[(e.settled < t0) & (e.ts >= t0 - 180 * DAY)]
    x = (p.payout - p.ask).groupby(p.sector).agg(["sum", "size"])
    return b.sector.map(x["sum"] / (x["size"] + 500)).fillna(0).ge(-0.02).values


IDEA = idea("copy_sector_bias", "2026-12-22", "Live top 5, skipping sport x market types where the whole pool loses 2c+", "queued", "overnight round 2",
            select=bar(50, 0.10, top=5, rank="shrunk"), bet=both(SKIP15, fair_market))
