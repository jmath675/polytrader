"""Top 2/3/5 traders in each sector, skipping a sector at any re-pick where nobody is good enough (Dec 23, 2026).

Set before looking at results. A sector is a sport ("nba"), a bet type ("nba total") or a lean ("nba under").
Bar at each re-pick, from the last 120 days only: shrunk return 10%+ on 50+ copies in a sport, 30+ in a type or lean.
"blend" shrinks a lean's return toward the same trader's sport record instead of toward zero.
Copies, one bet a game and 7 re-pick days as in pairs_long_record.py. Pass = 90% range above zero, both halves positive,
and more profit than the 5 pairs. python -m backtest.leans [file]   (~1 min)
"""
import os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd
from polytrader.scout import PAIR_MAX_ENTRIES
from .engine import DAY, copy_roi, drop_postponed, first_quote_after, gate, weeks_for

WIDE = os.path.join(os.path.dirname(__file__), "us_copies_wide.csv.gz")
STAKE, LEVELS, TOPS = 15, ("sport", "type", "lean", "blend"), (2, 3, 5)


def load(path):
    d = pd.read_csv(path)
    if "us_ask60" in d: d = first_quote_after(drop_postponed(d))   # pull_history --leans has already dropped them
    d["ask"] = d.us_ask30
    d = d[gate(d)].copy()
    d["roi"] = copy_roi(d.ask, d.payout)
    d["settled"] = d.ts + d.hours_before.clip(lower=0) * 3600 + 4 * 3600
    d["sport"], d["lean"] = d.title.str.split().str[0], d.sector
    d["type"] = d.sector.str.replace(r" (over|under)$", " total", regex=True).str.replace(r" (fav|dog)$", "", regex=True)
    return d.sort_values("ts", kind="stable").reset_index(drop=True)


def score(h, col, n=30, prior=None):
    """Return per trader + sector with n+ copies, shrunk by 100 copies at `prior` (0, or the trader's sport record)."""
    g = h.assign(sector=h[col]).groupby(["trader", "sector"]).agg(n=("roi", "size"), ret=("roi", "mean"), sport=("sport", "first")).reset_index()
    g = g[g.n >= n]
    p = 0.0 if prior is None else pd.MultiIndex.from_frame(g[["trader", "sport"]]).map(prior).to_numpy(float)
    g["score"] = (g.ret * g.n + 100 * p) / (g.n + 100)
    return g.sort_values("score", ascending=False)


def one_day(args):
    """All rules for one re-pick weekday -> {rule: bets}, plus every lean's past score next to its next week."""
    path, o = args
    d = load(path); W = weeks_for(d); at = d.ts.values
    got, skill, picked = {}, [], []
    for w in range(len(W)):
        t = int(W[0].timestamp()) + (o + 7 * w) * DAY
        h = d.iloc[np.searchsorted(at, t - 120 * DAY):np.searchsorted(at, t)]
        h = h[h.settled < t]
        if "n120" in h: h = h[h.trader.map(h.groupby("trader").n120.last()) <= PAIR_MAX_ENTRIES]
        b = d.iloc[np.searchsorted(at, t):np.searchsorted(at, t + 7 * DAY)]
        b = b[(b.hours_before >= .25) & (b.sector != "nba ml fav")]
        g = h.groupby(["trader", "sport"]).roi.agg(["sum", "size"])
        s = {"sport": score(h, "sport", 50), "type": score(h, "type"), "lean": score(h, "lean"),
             "blend": score(h, "lean", prior=g["sum"] / (g["size"] + 100))}
        copy = lambda p, col: b[pd.MultiIndex.from_frame(b[["trader", col]]).isin(pd.MultiIndex.from_frame(p[["trader", "sector"]]))].assign(w=w)
        pairs = s["sport"][s["sport"].ret > .05].head(5)
        got.setdefault("5 pairs (today's rule)", []).append(copy(pairs, "sport"))
        for lv in LEVELS:
            good, col = s[lv][s[lv].score >= .10], "lean" if lv == "blend" else lv
            for k in TOPS + (999,):
                p = good.groupby("sector").head(k)
                got.setdefault(f"{lv}, " + ("everyone over the bar" if k == 999 else f"top {k}"), []).append(copy(p, col))
                if k == 5: picked.append((lv, len(p), p.sector.nunique()))
        if o == 0:
            m = s["lean"].merge(b.groupby(["trader", "lean"]).roi.agg(["sum", "size"]).reset_index(), left_on=["trader", "sector"], right_on=["trader", "lean"])
            m["sport_score"] = pd.MultiIndex.from_frame(m[["trader", "sport"]]).map(g["sum"] / (g["size"] + 100))
            skill.append(m.assign(w=w))
    out = {k: pd.concat(v).sort_values("ts", kind="stable").drop_duplicates("event")[["trader", "lean", "w", "ts", "settled", "ask", "roi"]] for k, v in got.items()}
    return out, pd.concat(skill) if skill else None, picked, len(W)


def report(path=WIDE):
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as ex:
        days = list(ex.map(one_day, [(path, o) for o in range(7)]))
    nw, ix = days[0][3], np.random.default_rng(0).integers(0, days[0][3], (2000, days[0][3]))
    rows = []
    for name in days[0][0]:
        bs = [d[0][name] for d in days]; a = pd.concat(bs)
        wk = np.stack([np.bincount(a.w, a.roi, nw), np.bincount(a.w, minlength=nw)], 1); m = nw // 2
        r = lambda x: 100 * x[..., 0].sum(-1) / np.maximum(x[..., 1].sum(-1), 1)
        lo, hi = np.percentile(r(wk[ix]), [5, 95]); drop, best = [], []
        for b in bs:
            c = (b.sort_values("settled").roi * STAKE).cumsum(); drop.append((c - c.cummax().clip(lower=0)).min())
            best.append((b.roi.sum() - b.roi.nlargest(10).sum()) / max(len(b) - 10, 1) * 100)
        rows.append(dict(rule=name, roi=r(wk), lo=lo, hi=hi, h1=r(wk[:m]), h2=r(wk[m:]), bets=len(a) / 7, pnl=a.roi.sum() * STAKE / 7,
                         drop=np.mean(drop), no10=np.mean(best), days=" ".join(f"{b.roi.mean() * 100:+.0f}" for b in bs)))
    print(pd.DataFrame(rows).round(1).to_string(index=False))
    pk = pd.DataFrame([p for d in days for p in d[2]], columns=["level", "slots", "sectors"]).groupby("level").mean().round(1)
    print("average picks and sectors followed, top 5:", pk.to_dict("index"))
    k = days[0][1]
    for col in ("score", "sport_score"):
        q = k.groupby(pd.cut(k[col], [-9, -.05, 0, .05, .10, 9]))[["sum", "size"]].sum()
        print(f"next week by past {col}:", ", ".join(f"{i}: {v['sum'] / max(v['size'], 1):+.1%} on {v['size']:.0f}" for i, v in q.iterrows()))
    a = pd.concat([d[0]["lean, top 3"].assign(h=lambda x: x.w >= nw // 2) for d in days])
    t = a.groupby("lean").roi.agg(["mean", "size"]); t["h1"], t["h2"] = a[~a.h].groupby("lean").roi.mean(), a[a.h].groupby("lean").roi.mean()
    t["size"] /= 7
    print("lean, top 3, by lean:\n" + (t[t["size"] >= 10].sort_values("mean", ascending=False) * [100, 1, 100, 100]).round(1).to_string())


if __name__ == "__main__":
    report(*sys.argv[1:2])
