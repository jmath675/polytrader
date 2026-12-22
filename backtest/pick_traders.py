"""Three ways to pick better traders to copy (Dec 22, 2026), against the live rule on the same weeks, prices and fees.

Set before looking at results. Pass = 2+ points a bet over the live rule, 90% range of that gap (weeks resampled) above zero,
both halves of the year positive, and still ahead of live without its best trader.
1. Skill vs luck (Yale "Wisdom of the Few"): flip each game's profit at random; skilled = real profit in the top 5% of flips
   (z > 1.645, the normal limit of 10,000 flips). Games, not bets, are flipped: bets on one game win or lose together.
2. Trader + sport pairs: slices_top5 was the best of a big sweep, so also (a) choose the settings each week from past weeks only,
   (b) compare with 5 random pairs that clear the same bar, (c) compare with the same traders' other sports.
3. Bet size: scale by the trader's own stake, using only medians and averages known before the bet (needs copy_sizes.csv.gz).
4. Agree (added after 1-3, so not set beforehand): bets where the trader is a live pick and that sport is one of the top pairs.
   One bet per game, like the live bot.

python -m backtest.pick_traders [skill|pairs|size|agree]
"""
import os, sys
import numpy as np
import pandas as pd
from .engine import DATA, DAY, copy_roi, drop_postponed, gate, weeks_for

SIZES = os.path.join(os.path.dirname(__file__), "copy_sizes.csv.gz")
Z = 1.645


def flip_z(profit, trader, event):
    """Per trader: total profit over the spread it would have if each game's profit had a random sign."""
    g = profit.groupby([trader, event]).sum()
    t = g.groupby(level=0)
    return t.sum() / np.sqrt((g ** 2).groupby(level=0).sum())


def stats(p, by):
    s = p.groupby(by).roi.agg(n="size", ret="mean")
    s["shrunk"] = s.ret * s.n / (s.n + 100)
    return s


def top(s, n, ret, k):
    return s[(s.n >= n) & (s.ret > ret)].nlargest(k, "shrunk").index


def walk(e, weeks, pick, by=("trader",), look=60):
    """pick(copies settled before Monday) -> index of traders or trader x sport pairs; copy them for the next 7 days."""
    out = []
    for i, w in enumerate(weeks):
        t0 = int(w.timestamp())
        ids = pick(e[(e.settled < t0) & (e.ts >= t0 - look * DAY)], t0)
        b = e[(e.ts >= t0) & (e.ts < t0 + 7 * DAY) & (e.hours_before >= 0.25)]
        k = b.trader if len(by) == 1 else pd.MultiIndex.from_frame(b[list(by)])
        out.append(b[k.isin(ids)].assign(week=i))
    return pd.concat(out)


def compare(name, b, base, nw, stake=None, seed=1):
    """ROI of b, and its gap to base with weeks resampled together."""
    st = pd.Series(1.0, b.index) if stake is None else stake
    wk = lambda v, w: np.bincount(w, v, nw)
    a, s, c, m = wk(b.roi * st, b.week), wk(st, b.week), wk(base.roi, base.week), wk(base.roi * 0 + 1, base.week)
    i = np.random.default_rng(seed).integers(0, nw, (4000, nw))
    r = a[i].sum(1) / s[i].sum(1); d = r - c[i].sum(1) / m[i].sum(1)
    q = lambda v: "[%+.1f, %+.1f]" % tuple(np.percentile(v, [5, 95]) * 100)
    h = nw // 2
    best = (b.roi * st).groupby(b.trader).sum().idxmax(); x = b.trader != best
    print(f"{name:34s} {a.sum() / s.sum():+.1%} {q(r)} on {len(b)} | vs live {a.sum() / s.sum() - base.roi.mean():+.1%} {q(d)} | "
          f"halves {a[:h].sum() / s[:h].sum():+.1%} / {a[h:].sum() / s[h:].sum():+.1%} | no best trader "
          f"{(b.roi * st)[x].sum() / st[x].sum():+.1%} | green {(a > 0).sum()}/{nw}", flush=True)


def skill(e, raw, weeks, live):
    def copies(p, t0):
        s = stats(p, "trader"); s["z"] = flip_z(p.payout - p.price, p.trader, p.event)
        return s[(s.n >= 50) & (s.z > Z)].nlargest(5, "z").index

    def own(p, t0):   # every bet the trader made since the data starts, whether or not we could have copied it
        r = raw[raw.settled < t0]
        s = pd.DataFrame({"n": r.groupby("trader").size(), "z": flip_z(r.payout - r.price, r.trader, r.event)})
        return s[(s.n >= 50) & (s.z > Z)].nlargest(5, "z").index

    compare("skill, last 60 days of copies", walk(e, weeks, copies), live, len(weeks))
    compare("skill, all own bets so far", walk(e, weeks, own), live, len(weeks))
    odd = raw.event % 2 == 1; z = {}
    for k, r in (("a", raw[odd]), ("b", raw[~odd])):
        n = r.groupby("trader").size()
        z[k] = flip_z(r.payout - r.price, r.trader, r.event)[n[n >= 50].index]
    z = pd.DataFrame(z).dropna(); s = z.a > Z
    print(f"split games in two: {s.mean():.1%} of {len(z)} traders look skilled on one half, {(z.b[s] > Z).mean():.0%} of those on the other")


def pairs(e, weeks, live):
    by, nw = ["trader", "sport"], len(weeks)
    past = [stats(e[(e.settled < (t0 := int(w.timestamp()))) & (e.ts >= t0 - 60 * DAY)], by) for w in weeks]
    new = [e[(e.ts >= (t0 := int(w.timestamp()))) & (e.ts < t0 + 7 * DAY) & (e.hours_before >= 0.25)] for w in weeks]
    ix = [pd.MultiIndex.from_frame(b[by]) for b in new]
    run = lambda n, ret, k: [new[i][ix[i].isin(top(past[i], n, ret, k))].assign(week=i) for i in range(nw)]
    five = pd.concat(run(30, .10, 5))
    compare("pairs top 5", five, live, nw)
    grid = {(n, r, k): run(n, r, k) for n in (20, 30, 50) for r in (0, .05, .10, .20) for k in (5, 10, 15, 20, 30)}
    pnl = {c: (np.array([p.roi.sum() for p in ps]), np.array([len(p) for p in ps])) for c, ps in grid.items()}
    roi = {c: a.sum() / n.sum() for c, (a, n) in pnl.items()}
    print("all 60 settings, average return by number of pairs:", {k: f"{np.mean([v for c, v in roi.items() if c[2] == k]):+.1%}" for k in (5, 10, 15, 20, 30)},
          f"| {np.mean([v > live.roi.mean() for v in roi.values()]):.0%} beat live")
    start, nested = 13, []
    for i in range(start, nw):   # settings with the best return over earlier weeks (the last one has not fully settled)
        c = max(pnl, key=lambda c: pnl[c][0][:i - 1].sum() / max(pnl[c][1][:i - 1].sum(), 1))
        nested.append(grid[c][i])
    late = live[live.week >= start]
    compare(f"pairs, settings picked live (wk {start}+)", pd.concat(nested).assign(week=lambda d: d.week - start),
            late.assign(week=late.week - start), nw - start)
    rng, ok = np.random.default_rng(0), [p[(p.n >= 30) & (p.ret > .10)].index for p in past]
    each = [new[i].groupby(by).roi.agg(["sum", "size"]).reindex(ok[i]).fillna(0).to_numpy() for i in range(nw)]
    rnd = []
    for _ in range(2000):
        t = sum(v[rng.permutation(len(v))[:5]].sum(0) for v in each); rnd.append(t[0] / t[1])
    print(f"5 random pairs over the same bar: average {np.mean(rnd):+.1%}; top 5 beats {(np.array(rnd) < five.roi.mean()).mean():.0%} of 2,000 draws")
    oth = []
    for i in range(nw):
        ids = top(past[i], 30, .10, 5)
        oth.append(new[i][new[i].trader.isin(ids.get_level_values(0)) & ~ix[i].isin(ids)].assign(week=i))
    compare("same traders, other sports", pd.concat(oth), live, nw)
    print("by sport:", {k: f"{g.roi.mean():+.0%} on {len(g)}" for k, g in five.groupby("sport") if len(g) >= 50})
    return five


def with_sizes(b):
    """Adds usd (their first-30s stake), med and avg (their median and mean stake over the 60 days before)."""
    z = pd.read_csv(SIZES).sort_values(["trader", "ts"], kind="stable")
    z["key"] = z.price.round(6)
    at = pd.to_datetime(z.ts, unit="s")
    r = z.set_index(at).groupby("trader").usd.rolling("60D", closed="left")
    z["med"], z["avg"], z["seen"] = r.median().values, r.mean().values, r.count().values
    z = z[z.seen >= 20].drop_duplicates(["trader", "ts", "key"], keep=False)   # two outcomes at one second and price: unknown
    return b.assign(key=b.price.round(6)).reset_index(drop=True).merge(z[["trader", "ts", "key", "usd", "med", "avg"]], how="left", on=["trader", "ts", "key"])


def sized(name, b, base, nw):
    b = with_sizes(b).query("usd.notna() and med > 0").sort_values("ts", kind="stable")
    pool = b.groupby("week").avg.transform(lambda a: a.expanding().mean())
    compare(f"{name}, 5x cap", b, base, nw, (b.usd / pool).clip(upper=5))


def size(books, nw):
    for name, b in books.items():
        b = with_sizes(b); has = b.usd.notna() & (b.med > 0)
        print(f"{name}: size known for {has.mean():.0%} of bets")
        b = b[has].sort_values("ts", kind="stable")
        compare(f"{name}, 0.5-2x their median", b, b, nw, (b.usd / b.med).clip(.5, 2))
        pool = b.groupby("week").avg.transform(lambda a: a.expanding().mean())   # the week's picks so far, this bet's trader included
        k = b.usd / pool
        print(f"{name}: biggest uncapped bet {k.max():.0f}x flat, top 1% of bets hold {k.nlargest(len(k) // 100).sum() / k.sum():.0%} of the money")
        compare(f"{name}, % of their dollars, 5x cap", b, b, nw, (b.usd / pool).clip(upper=5))
        compare(f"{name}, % of their dollars, no cap", b, b, nw, b.usd / pool)


def agree(e, weeks, live0):
    nw, key = len(weeks), ["trader", "ts", "event", "title", "price", "payout"]
    first = lambda b: b.sort_values("ts", kind="stable").drop_duplicates("event")
    live = first(live0); compare("live, 1 bet a game", live, live, nw)
    for k in (5, 10, 15):
        p = walk(e, weeks, lambda p, t0: top(stats(p, ["trader", "sport"]), 30, .10, k), ("trader", "sport"))
        compare(f"top {k} pairs, 1 bet a game", first(p), live, nw)
        m = live0.merge(p[key].drop_duplicates(), on=key, how="left", indicator=True)
        yes, no = first(m[m._merge == "both"]), first(m[m._merge != "both"])
        compare(f"live and top {k} pairs agree", yes, live, nw)
        sized(f"live and top {k} pairs agree", yes, live, nw)
        compare(f"live only ('vs live' = vs agree)", no, yes, nw)


def main(what):
    raw = drop_postponed(pd.read_csv(DATA))
    raw["settled"] = raw.ts + raw.hours_before.clip(lower=0) * 3600 + 4 * 3600
    raw["sport"], raw["ask"] = raw.title.str.split().str[0], raw.us_ask30
    e = raw[gate(raw)].copy()
    e["roi"] = copy_roi(e.ask, e.payout)
    e = e.reset_index(drop=True)
    weeks = weeks_for(e); nw = len(weeks)
    live = walk(e, weeks, lambda p, t0: top(stats(p, "trader"), 50, .10, 5))
    compare("live rule", live, live, nw)
    if what in ("skill", "all"):
        skill(e, raw, weeks, live)
    if what in ("pairs", "all"):
        pairs(e, weeks, live)
    if what in ("agree", "all"):
        agree(e, weeks, live)
    if what in ("size", "all"):
        size({"live": live, "pairs": walk(e, weeks, lambda p, t0: top(stats(p, ["trader", "sport"]), 30, .10, 5), ("trader", "sport"))}, nw)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
