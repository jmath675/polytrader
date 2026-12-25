"""Would our own resting orders have filled, and do the filled ones pay? Uses the exchange's public trade log.

python -m backtest.resting_orders fills <tape.csv>   tape rows of the resting_bets.csv.gz markets -> resting_fills.csv.gz
python -m backtest.resting_orders                    prints the summary
The 54 GB log is read by .github/workflows/resting-orders.yml. A resting order pays no fee.
`grp`: live = bets of the old live rule (top 5 trader + sport pairs, re-picked weekly), random = 40 bets each of 300 random traders,
signal = the blank_page picks (one bet a game, chosen from earlier weeks only; its 1c cutoff was picked after seeing results).
"""
import os
import sys
import numpy as np
import pandas as pd
from .engine import copy_roi, FEE

HERE = os.path.dirname(os.path.abspath(__file__))
BETS, FILLS = os.path.join(HERE, "resting_bets.csv.gz"), os.path.join(HERE, "resting_fills.csv.gz")
QUEUE = 1000   # contracts that must trade at our price or better before an order at the back of the line fills


def orders(b):
    """bid = join the best bid 30s after the trader; bid_1c = one cent better, still under the ask; trader = their own price."""
    bid = 1 - b.us_opp30
    return {"bid": bid, "bid_1c": np.maximum(bid, np.minimum(bid + .01, b.us_ask30 - .01)),
            "trader": np.minimum(b.price, b.us_ask30 - .001)}


def fill_times(t, p, q, px, start, end):
    """Seconds to a fill (nan = never): any trade at our price or better / QUEUE contracts of those / a trade at a worse price
    for the seller than ours, which must have hit us first. t, p, q = our side's trade times (sorted), prices, sizes."""
    i, j = np.searchsorted(t, start, "right"), np.searchsorted(t, end, "right")
    t, p, q = t[i:j], p[i:j], q[i:j]
    first = lambda ok: t[ok.argmax()] - start if ok.any() else np.nan
    at = p <= px + 1e-9
    return first(at), first(np.cumsum(q * at) >= QUEUE), first(p < px - 1e-9)


def fills(tape):
    x = pd.read_csv(tape, names=["t", "slug", "p", "q"])
    x["t"] = pd.to_datetime(x.t, utc=True, format="ISO8601").astype("datetime64[ns, UTC]").astype("int64") / 1e9
    x = {s: g for s, g in x.sort_values("t").groupby("slug")}
    b, none = pd.read_csv(BETS), np.array([])
    px = pd.DataFrame(orders(b))
    out = []
    for r in b.itertuples():
        g = x.get(r.slug)
        t, p, q = (none, none, none) if g is None else (g.t.values, g.p.values, g.q.values)
        for name in px:
            f = fill_times(t, p if r.side == "long" else 1 - p, q, px[name][r.Index], r.ts + 30, r.gs - 900)
            out.append((r.Index, name, round(px[name][r.Index], 4), len(t), *np.round(f, 1)))
    pd.DataFrame(out, columns=["bet", "order", "px", "market_trades", "touch", "queue", "through"]).to_csv(FILLS, index=False)


def per_bet(b):
    """bets x orders with roi and closing gain (cents) of a filled order."""
    f = pd.read_csv(FILLS).merge(b, left_on="bet", right_index=True)
    f["roi"], f["clv"] = (f.payout / f.px - 1) * 100, (f.us_ask30 - f.px) * 100 + f.clv_c
    return f


def ci(g, col):
    """Mean and 90% margin, with bets on the same game counted as one draw."""
    g = g.dropna(subset=[col])
    if len(g) < 2: return np.nan, np.nan
    m = g[col].mean()
    s = (g[col] - m).groupby(g.event).sum()
    return m, 1.645 * np.sqrt((s ** 2).sum()) / len(g)


def usable(b):
    """A normal book (0 to 6c gap), an ask near the trader's price, and time left before the 15-minute cut-off."""
    gap = b.us_ask30 + b.us_opp30 - 1
    return b[gap.between(0, .0601) & ((b.us_ask30 - b.price).abs() <= .05) & (b.ts + 30 < b.gs - 900)]


def main():
    b = usable(pd.read_csv(BETS))
    for grp, g in b.groupby("grp"):
        fee = FEE * g.us_ask30 * (1 - g.us_ask30) * 100
        print(f"{grp}: {len(g)} bets, {g.trader.nunique()} traders. Pay the ask: {(copy_roi(g.us_ask30, g.payout) * 100).mean():+.1f}%, {(g.clv_c - fee).mean():+.2f}c by the close")
    f = per_bet(b)
    f = pd.concat([f, f[(f.grp == "signal") & f.title.str.startswith("nba ")].assign(grp="signal nba")])
    for (grp, o), g in f.groupby(["grp", "order"]):
        for how in ("touch", "queue", "through"):
            y = g[g[how].notna()]
            (r, rm), (c, cm), (cn, _) = ci(y, "roi"), ci(y, "clv"), ci(g[g[how].isna()], "clv")
            late = y[y.ts > g.ts.median()]
            print(f"{grp:6} {o:6} {how:7} fills {len(y) / len(g):.0%} ({len(y)}): {r:+.1f}% ±{rm:.1f}, late half {late.roi.mean():+.1f}%, {c:+.2f}c ±{cm:.2f}, late {late.clv.mean():+.2f}c | unfilled {cn:+.2f}c")


if __name__ == "__main__":
    fills(sys.argv[2]) if sys.argv[1:2] == ["fills"] else main()
