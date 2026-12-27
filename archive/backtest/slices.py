"""Dec 16 research: slices vs whole traders, slice-count sweep, market-type slices, agreement bets.

python -m backtest.slices  -> backtest/slices_results.csv, backtest/agreement_results.csv (runs in ~1 min on saved data)

Same data, costs and 15-min skip as the suite (engine.load drops postponed games). A slice = trader x key, where key is
sport ("nba"), market type ("ml"/"spread"/"total") or both ("nba_total"). Each Monday, slices are scored on copies settled
in the last 60 days; picks = slices with n+ copies and return > ret, top K by shrunk return (ret x n / (n + 100)).
Overfitting check: the best config on the first 26 weeks is scored on the last 26 weeks it never saw.
"""
import os
import numpy as np
import pandas as pd
from .engine import load, weeks_for, walk_forward, bar, trailing_stats, DAY

HERE = os.path.dirname(__file__)
SKIP15 = lambda b: b[b.hours_before >= 0.25]
KEYS = {"sport": lambda e: e.sport, "mtype": lambda e: e.mt, "sport_mtype": lambda e: e.sport + "_" + e.mt}


def slice_weeks(e, key, weeks, look=60):
    """Per week: (trailing slice stats, that week's bets with their slice). Computed once per key, filtered per config."""
    e = e.assign(sl=KEYS[key](e))
    out = []
    for w in weeks:
        t0 = int(w.timestamp())
        past = e[(e.settled < t0) & (e.ts >= t0 - look * DAY)]
        s = past.groupby(["trader", "sl"]).roi.agg(["size", "mean"])
        s["shrunk"] = s["mean"] * s["size"] / (s["size"] + 100)
        out.append((w, s.sort_values("shrunk", ascending=False), SKIP15(e[(e.ts >= t0) & (e.ts < t0 + 7 * DAY)])))
    return out


def slice_wf(sw, n, ret, top, within=None):
    """Weekly walk-forward over slices. within: optional {week: trader list} to restrict slices to those traders."""
    parts = []
    for w, s, b in sw:
        s = s[(s["size"] >= n) & (s["mean"] > ret)]
        if within is not None:
            s = s[s.index.get_level_values(0).isin(within[w])]
        if top:
            s = s.head(top)
        idx = pd.MultiIndex.from_arrays([b.trader, b.sl])
        parts.append(b[idx.isin(s.index)].assign(week=w.date(), npick=len(s)))
    return parts


def picks_by_week(e, select, weeks, look=60):
    out = {}
    for w in weeks:
        t0 = int(w.timestamp())
        out[w] = list(select(trailing_stats(e[(e.settled < t0) & (e.ts >= t0 - look * DAY)])))
    return out


def summarize(parts, seed=1):
    """Same output as engine.summarize, with a vectorized week bootstrap (the grid calls it ~800 times)."""
    b = pd.concat(parts)
    s = np.array([p.roi.sum() for p in parts if len(p)])
    c = np.array([len(p) for p in parts if len(p)])
    out = dict(traders_wk=round(np.mean([p.npick.iloc[0] if len(p) else 0 for p in parts]), 1), bets=len(b),
               roi=None, lo90=None, hi90=None, pnl10=round(b.roi.sum() * 10), green=f"{(s > 0).sum()}/{len(parts)}")
    if len(b):
        i = np.random.default_rng(seed).integers(0, len(s), (1000, len(s)))
        boot = s[i].sum(1) / c[i].sum(1)
        out.update(roi=round(b.roi.mean() * 100, 2), lo90=round(np.percentile(boot, 5) * 100, 1),
                   hi90=round(np.percentile(boot, 95) * 100, 1))
    return out


def halves(parts):
    k = len(parts) // 2
    return (("all", parts), ("h1", parts[:k]), ("h2", parts[k:]))


def run_grid(e, weeks):
    rows = []
    live = bar(50, 0.10, top=5, rank="shrunk")
    for label, ps in halves(walk_forward(e, live, lambda b, e: b.hours_before >= 0.25, weeks=weeks)):
        rows.append(dict(test="baseline", key="trader", n=50, ret=0.10, top=5, half=label, **summarize(ps)))
    top5 = picks_by_week(e, live, weeks)
    for key in KEYS:
        sw = slice_weeks(e, key, weeks)
        # (a) current strategy, but only each top-5 trader's strong slices
        for ret in (-9, 0.0, 0.05, 0.10):
            for n in (10, 20, 30):
                for label, ps in halves(slice_wf(sw, n, ret, 0, within=top5)):
                    rows.append(dict(test="top5_strong_slices", key=key, n=n, ret=ret, top=0, half=label, **summarize(ps)))
        # (b) slices picked from the whole pool, sweep count and thresholds
        for n in (20, 30, 50):
            for ret in (0.0, 0.05, 0.10, 0.20):
                for top in (5, 10, 15, 20, 30, 50, 0):
                    for label, ps in halves(slice_wf(sw, n, ret, top)):
                        rows.append(dict(test="pool_slices", key=key, n=n, ret=ret, top=top, half=label, **summarize(ps)))
        print(key, "done", flush=True)
    return pd.DataFrame(rows)


def agreement(e, weeks, strat_parts, tracked):
    """Flag a copied bet as 'agreed' if another tracked trader (this week's set) already holds the same side
    (same event, market title and payout) from an earlier bet. Return the flagged bets."""
    out = []
    for p in strat_parts:
        if not len(p):
            continue
        w = pd.Timestamp(p.week.iloc[0], tz="UTC")
        t0 = int(w.timestamp())
        pool = e[(e.ts >= t0 - 14 * DAY) & (e.ts < t0 + 7 * DAY) & e.trader.isin(tracked[w])]
        first = pool.groupby(["event", "title", "payout", "trader"]).ts.min().reset_index()
        m = p.reset_index().merge(first, on=["event", "title", "payout"], suffixes=("", "_o"))
        m = m[(m.trader_o != m.trader) & (m.ts_o < m.ts)]
        p = p.assign(agree=p.index.isin(m["index"]).astype(int))
        cnt = m.groupby("index").trader_o.nunique()
        p["n_agree"] = cnt.reindex(p.index).fillna(0).astype(int)
        out.append(p)
    return pd.concat(out)


def agree_stats(b, label, seed=1):
    rng = np.random.default_rng(seed)
    wk = sorted(b.week.unique())
    g = {w: b[b.week == w] for w in wk}
    diffs, size2 = [], []
    for _ in range(1000):
        s = pd.concat([g[w] for w in rng.choice(wk, len(wk))])
        a, so = s[s.agree == 1].roi, s[s.agree == 0].roi
        if len(a):
            diffs.append(a.mean() - so.mean())
        st = np.where(s.agree == 1, 2.0, 1.0)
        size2.append((s.roi * st).sum() * 10 - s.roi.sum() * 10)
    a, so = b[b.agree == 1], b[b.agree == 0]
    st = np.where(b.agree == 1, 2.0, 1.0)
    return dict(set=label, bets=len(b), agreed=len(a), agreed_roi=round(a.roi.mean() * 100, 2),
                agreed_win=round((a.payout > 0.5).mean() * 100, 1), solo_roi=round(so.roi.mean() * 100, 2),
                solo_win=round((so.payout > 0.5).mean() * 100, 1),
                diff_lo90=round(np.percentile(diffs, 5) * 100, 1), diff_hi90=round(np.percentile(diffs, 95) * 100, 1),
                agreed_price=round(a.price.mean(), 3), solo_price=round(so.price.mean(), 3),
                flat_pnl=round(b.roi.sum() * 10), x2_pnl=round((b.roi * st).sum() * 10),
                x2_roi=round((b.roi * st).sum() / st.sum() * 100, 2),
                x2_gain_lo90=round(np.percentile(size2, 5)), x2_gain_hi90=round(np.percentile(size2, 95)),
                agreed_h1_roi=round(a[a.week < wk[len(wk) // 2]].roi.mean() * 100, 2),
                agreed_h2_roi=round(a[a.week >= wk[len(wk) // 2]].roi.mean() * 100, 2))


def main():
    e = load()
    weeks = weeks_for(e)
    grid = run_grid(e, weeks)
    grid.to_csv(os.path.join(HERE, "slices_results.csv"), index=False)

    live = bar(50, 0.10, top=5, rank="shrunk")
    top5 = picks_by_week(e, live, weeks)
    bar_all = picks_by_week(e, bar(50, 0.10), weeks)
    wide = picks_by_week(e, bar(30, 0.0), weeks)
    t5 = walk_forward(e, live, lambda b, e: b.hours_before >= 0.25, weeks=weeks)
    sl10 = slice_wf(slice_weeks(e, "sport", weeks), 30, 0.10, 10)
    sl10_tr = {pd.Timestamp(p.week.iloc[0], tz="UTC") if len(p) else w: sorted(p.trader.unique()) if len(p) else []
               for p, w in zip(sl10, weeks)}
    rows = [agree_stats(agreement(e, weeks, t5, top5), "top5 bets, agree = other top-5 trader"),
            agree_stats(agreement(e, weeks, t5, bar_all), "top5 bets, agree = any live-bar trader (~13)"),
            agree_stats(agreement(e, weeks, t5, wide), "top5 bets, agree = any 30+/>0% trader (~70)"),
            agree_stats(agreement(e, weeks, walk_forward(e, bar(50, 0.10), lambda b, e: b.hours_before >= 0.25,
                                                         weeks=weeks), bar_all),
                        "live-bar bets, agree = other live-bar trader"),
            agree_stats(agreement(e, weeks, sl10, sl10_tr), "top-10 sport slices, agree = other slice trader")]
    ag = pd.DataFrame(rows)
    ag.to_csv(os.path.join(HERE, "agreement_results.csv"), index=False)
    print(ag.T.to_string())


if __name__ == "__main__":
    main()
