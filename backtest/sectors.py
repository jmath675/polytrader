"""Dec 20 (user): ROI per fine sector (sport x bet type x side), to choose which sectors to switch on.

python -m backtest.sectors  -> backtest/sectors_results.csv (+ a sector-gate test printed), ~1 min on saved data.

Same data, costs and 15-min skip as the suite. For each sector: every copy in the US pool ("all") and the bets the
best research idea (slices_top10) would have copied ("top10"), each split into first and second half of the window
so a sector only counts as good or bad if both halves agree. Over/under and spread fav/dog need the `sector` column
that backtest-history writes since Dec 20; older data shows them as "total" / "spread".
Sector gate test (one frozen config, no sweep): each Monday, switch off sectors whose all-pool copies in the last
60 days returned below -3% on 200+ bets; compare slices_top10 with and without the gate.
"""
import os
import numpy as np
import pandas as pd
from polytrader.sectors import sector_of
from .engine import load, walk_forward, summarize, bar, min_minutes_before, DAY

HERE = os.path.dirname(__file__)
SKIP15 = min_minutes_before(15)
TOP10 = bar(30, 0.10, top=10, rank="shrunk")
GATE_LOOK, GATE_N, GATE_RET = 60, 200, -0.03


def with_sectors(e):
    if "sector" not in e or e.sector.isna().all():
        fav = e.price >= 0.5
        keys = pd.Series(list(zip(e.title, fav)), index=e.index)
        e["sector"] = keys.map({k: sector_of(k[0], "", k[0].split()[0], 0.6 if k[1] else 0.4) for k in set(keys)})
    return e


def table(b, mid, name):
    g = b.assign(h=np.where(b.ts < mid, "h1", "h2")).groupby(["sector", "h"]).roi.agg(["size", "mean"]).unstack("h")
    t = b.groupby("sector").roi.agg(["size", "mean"])
    out = pd.DataFrame({f"{name}_bets": t["size"], f"{name}_roi": (t["mean"] * 100).round(2),
                        f"{name}_h1": (g[("mean", "h1")] * 100).round(1), f"{name}_h2": (g[("mean", "h2")] * 100).round(1)})
    return out


def gate(e):
    def f(b, _):
        m = b.ts.min()
        t0 = m - (m - 4 * DAY) % (7 * DAY)   # that week's Monday 00:00 UTC (walk_forward's re-pick time)
        past = e[(e.settled < t0) & (e.ts >= t0 - GATE_LOOK * DAY)].groupby("sector").roi.agg(["size", "mean"])
        off = past[(past["size"] >= GATE_N) & (past["mean"] < GATE_RET)].index
        return SKIP15(b, e) & ~b.sector.isin(off)
    return f


def main():
    e = with_sectors(load())
    e = e[SKIP15(e, e)]
    mid = e.ts.median()
    picks = pd.concat(walk_forward(e, TOP10, SKIP15, by=["trader", "sport"]))
    res = table(e, mid, "all").join(table(picks, mid, "top10"), how="left").sort_values("all_bets", ascending=False)
    res.to_csv(os.path.join(HERE, "sectors_results.csv"))
    print(res.head(40).to_string())
    base = summarize(walk_forward(e, TOP10, SKIP15, by=["trader", "sport"]))
    gated = summarize(walk_forward(e, TOP10, gate(e), by=["trader", "sport"]))
    print("slices_top10       ", base)
    print("slices_top10 + gate", gated)


if __name__ == "__main__":
    main()
