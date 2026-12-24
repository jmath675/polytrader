"""Numbers behind the dashboard's Extended tab (Dec 24, user): where copies made money, at what prices, and what carries over.

All traders' copies in us_copies_wide.csv.gz that passed the live price gate, at the US ask, $1 flat each.
trader-bets.yml runs it daily and publishes the file next to the dashboard.

    python -m backtest.extended out.json [copies.csv.gz]
"""
import json
import os
import sys

import numpy as np
import pandas as pd

from . import engine as E

CLV = [-np.inf, -3, -1, 0, 1, 3, np.inf]
CLV_L = ["3¢+ worse", "1–3¢ worse", "0–1¢ worse", "0–1¢ better", "1–3¢ better", "3¢+ better"]
MIN_HALF = 100   # copies a trader needs in each half for the scatter


def stat(g):
    """n, ROI after fee, half-width of its 95% range (bets on the same game move together, so by game), ROI before fee."""
    m = g.roi.mean()
    e = (g.roi - m).groupby(g.event).sum()
    half = 1.96 * np.sqrt((e ** 2).sum()) / len(g) if len(e) > 1 else None
    return [len(g), round(m, 4), None if half is None else round(half, 4), round(g.gross.mean(), 4)]


def view(g):
    """The charts for one selection (everything, a sport, or a sport x bet type)."""
    px = [[int(k), *stat(x), round(x.payout.mean(), 4), round(x.ask.mean(), 4), round(x.cost.mean(), 4)]
          for k, x in g.groupby((g.ask * 10 + 1e-9).astype(int) * 10) if len(x) >= 30]
    return {"all": stat(g), "month": [[k, *stat(x)] for k, x in g.groupby("month")], "price": px,
            "clv": [[CLV_L[int(k)], *stat(x)] for k, x in g.groupby(pd.cut(g.clv_c, CLV, labels=False)) if len(x)]}


def carry(d, look=120):
    """Each month, sort traders into fifths by their last `look` days (ROI, then closing-price edge) and copy the next month."""
    out = {"roi": [], "clv_c": []}
    for m in sorted(d.month.unique())[2:]:
        t0 = pd.Timestamp(m + "-01", tz="UTC").timestamp()
        past = d[(d.settled < t0) & (d.ts >= t0 - look * E.DAY)].groupby("trader").agg(n=("roi", "size"), roi=("roi", "mean"), clv_c=("clv_c", "mean"))
        past, nxt = past[past.n >= 50], d[d.month == m]
        for k in out:
            if past[k].notna().sum() < 25:
                continue
            out[k].append(nxt.assign(q=nxt.trader.map(pd.qcut(past[k].dropna().rank(method="first"), 5, labels=False))).dropna(subset="q"))
    return {k: [[int(q) + 1, *stat(x)] for q, x in pd.concat(v).groupby("q")] for k, v in out.items() if v}


def halves(d, names):
    mid = d.ts.quantile(.5)
    a, b = (x.groupby("trader").roi.agg(["size", "mean"]) for x in (d[d.ts < mid], d[d.ts >= mid]))
    j = a.join(b, lsuffix="1", rsuffix="2", how="inner")
    j = j[(j.size1 >= MIN_HALF) & (j.size2 >= MIN_HALF)]
    return {"split": str(pd.Timestamp(mid, unit="s").date()),
            "rows": [[names.get(t, t), int(r.size1), round(r.mean1, 4), int(r.size2), round(r.mean2, 4)] for t, r in j.iterrows()]}


def build(path):
    d = E.load(path=path)
    d = d[d.n120 <= 6000].copy()   # above that it is a bot nobody can copy
    d["cost"] = d.ask + E.FEE * d.ask * (1 - d.ask)
    d["gross"] = d.payout / d.ask - 1
    d["sport"] = d.sector.str.split().str[0]
    d["month"] = pd.to_datetime(d.ts, unit="s").dt.strftime("%Y-%m")
    pool = json.load(open(os.path.join(os.path.dirname(__file__), "..", "state", "scout_us.json")))["pool"]
    views = {"": view(d)} | {k: view(g) for c in ("sport", "sector") for k, g in d.groupby(c) if len(g) >= 50}
    day = lambda t: str(pd.Timestamp(t, unit="s").date())
    return {"from": day(d.ts.min()), "to": day(d.ts.max()), "traders": int(d.trader.nunique()), "views": views,
            "carry": carry(d), "halves": halves(d, {w[:10]: v["name"] for w, v in pool.items()})}


if __name__ == "__main__":
    out = build(sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), "us_copies_wide.csv.gz"))
    with open(sys.argv[1], "w") as fh:
        json.dump(out, fh, separators=(",", ":"), allow_nan=False)
    v = out["views"][""]
    print(f"{v['all'][0]} copies, {out['from']} to {out['to']}, {len(out['views'])} views, ROI {v['all'][1]:+.2%} after fee, {v['all'][3]:+.2%} before")
