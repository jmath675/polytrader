"""Do extra loss limits help the live rule (top 5 trader + sport pairs, 120 days)? Dec 22, 2026.

Set before looking: a limit passes if the worst drop shrinks 20%+ and total profit falls 10% or less, averaged over the 7
re-pick days. A loss stop is insurance, so it is also judged on resampled years with the edge as tested, gone, and negative.

python -m backtest.loss_limits [wide|leans|us_copies] [nofav]   the pool of traders (wide = what the live scout sees), and nofav =
leave NBA favourites out of the record too, a harsher check of the same rule
"""
import sys
import numpy as np
import pandas as pd
from polytrader.scout import PAIR_MAX_ENTRIES
from .engine import DATA, DAY, load, weeks_for
from .pick_traders import stats, top, walk

STAKE, KEY = 15, ["trader", "sport"]


def drop(pnl):
    """Worst fall from a peak, starting at 0."""
    c = np.concatenate([[0], np.cumsum(pnl)])
    return (np.maximum.accumulate(c) - c).max()


def cold(b, e, by, k, below):
    """True where the last k copies (settled before the bet) of the same trader, or trader + sport, average under `below`."""
    out = pd.Series(False, b.index)
    hist = {i: g.sort_values("settled") for i, g in e.groupby(by)}
    for i, g in b.groupby(by):
        h = hist[i]; cs = np.concatenate([[0], h.roi.cumsum()]); j = np.searchsorted(h.settled, g.ts, side="left")
        out[g.index] = np.where(j >= k, (cs[j] - cs[np.maximum(j - k, 0)]) / k, np.inf) < below
    return out


def checked(b, e, k, below, daily):
    """Same as cold() by pair, but only checked when the pairs are picked, or once a day at 00:00 UTC."""
    return cold(b.assign(ts=b.ts // DAY * DAY if daily else b.t0), e, KEY, k, below)


def capped(b, per_day=None, open_usd=None, share=None):
    """Bets kept, in time order, when one trader is held to per_day bets, open_usd at risk, or a share of our last 50 bets."""
    keep, taken = [], []
    for r in b.sort_values("ts", kind="stable").itertuples():
        mine = [x for x in taken if x.trader == r.trader]
        ok = not (per_day and sum(x.ts // DAY == r.ts // DAY for x in mine) >= per_day)
        ok &= not (open_usd and (sum(x.settled > r.ts for x in mine) + 1) * STAKE > open_usd)
        ok &= not (share and len(taken) >= 50 and sum(x.trader == r.trader for x in taken[-50:]) >= share * 50)
        if ok:
            keep.append(r.Index); taken.append(r)
    return b.loc[keep]


def stopped(b, limit, weeks_off):
    """No new bets once settled profit is `limit` under its peak; start again from a fresh peak after weeks_off (None = never)."""
    b, keep, open_, bank, peak, until, hits = b.sort_values("ts", kind="stable"), [], [], 0., 0., 0, 0
    for r in b.itertuples():
        for x in sorted([x for x in open_ if x[0] <= r.ts]):
            bank += x[1]; peak = max(peak, bank); open_.remove(x)
            if peak - bank >= limit and x[0] >= until:
                hits += 1; until = np.inf if weeks_off is None else x[0] + weeks_off * 7 * DAY; peak = bank
        if r.ts >= until:
            keep.append(r.Index); open_.append((r.settled, r.roi * STAKE))
    return b.loc[keep], hits


def main():
    pool = next((a for a in sys.argv[1:] if a != "nofav"), "wide")
    e = load(path=DATA if pool == "us_copies" else DATA.replace("us_copies", f"us_copies_{pool}"))
    # NBA moneyline favourites count in a trader's record but are never bet, like the live bot
    if "nofav" in sys.argv: e = e[e.sector != "nba ml fav"].reset_index(drop=True)
    days = []
    for d in range(7):
        w = weeks_for(e) + pd.Timedelta(days=d)
        def pick(p, t0):   # the live scout skips traders with too many entries
            if "n120" in p: p = p[p.trader.map(p.sort_values("ts").groupby("trader").n120.last()) <= PAIR_MAX_ENTRIES]
            return top(stats(p, KEY), 50, .05, 5)
        b = walk(e, w, pick, KEY, 120)
        b = b[b.sector != "nba ml fav"].assign(t0=lambda x: x.week.map(lambda i: w[i].timestamp()))
        days.append(b.sort_values("ts", kind="stable").drop_duplicates("event"))
    half = e.ts.min() + 30 * DAY + (e.ts.max() - e.ts.min() - 30 * DAY) / 2
    rules = {"no extra limit": lambda b: b}
    for by, n in (("trader", "trader"), (KEY, "pair")):
        for k, lim in ((50, 0), (50, -.05), (30, -.10)):
            rules[f"pause {n}, last {k} < {lim:+.0%}"] = lambda b, by=by, k=k, lim=lim: b[~cold(b, e, by, k, lim)]
    rules |= {f"pause pair, last 50 < +0%, {n}": lambda b, d=d: b[~checked(b, e, 50, 0, d)] for n, d in (("weekly", False), ("daily", True))}
    rules |= {f"trader max {n} bets a day": lambda b, n=n: capped(b, per_day=n) for n in (3, 5)}
    rules |= {f"trader max ${n} open": lambda b, n=n: capped(b, open_usd=n) for n in (60, 100)}
    rules |= {f"trader max {s:.0%} of last 50": lambda b, s=s: capped(b, share=s) for s in (.4, .6)}
    rules |= {f"stop at -${n}, {'for good' if w is None else f'{w} weeks off'}": lambda b, n=n, w=w: stopped(b, n, w)[0]
              for n in (300, 400, 500, 600) for w in (4, None)}
    base = None
    for name, f in rules.items():
        k = [f(b) for b in days]
        roi, late = (np.mean([x.roi.mean() for x in v]) for v in (k, [x[x.ts > half] for x in k]))
        pnl = np.mean([x.roi.sum() * STAKE for x in k]); dd = [drop(x.sort_values("settled").roi * STAKE) for x in k]
        base = base or (pnl, np.mean(dd))
        ok = np.mean(dd) <= .8 * base[1] and pnl >= .9 * base[0]
        print(f"{name:32s} {roi:+.1%} (recent {late:+.1%}) on {np.mean([len(x) for x in k]):4.0f} | ${pnl:5.0f} ({pnl / base[0] - 1:+.0%}) | "
              f"worst drop avg ${np.mean(dd):.0f}, max ${max(dd):.0f} | {'PASS' if ok and name != 'no extra limit' else ''}", flush=True)
    for name in [n for n in rules if n.startswith(("pause pair, last 50", "trader max 3"))]:   # were the skipped bets really bad?
        cut = [b.drop(rules[name](b).index) for b in days]; allc = pd.concat(cut); wks = [g.roi.values for _, g in allc.groupby("week")]
        r = np.random.default_rng(1); q = [np.concatenate([wks[i] for i in r.integers(0, len(wks), len(wks))]).mean() for _ in range(2000)]
        print(f"{name}: skipped bets returned {allc.roi.mean():+.1%} [{np.percentile(q, 5):+.1%}, {np.percentile(q, 95):+.1%}], {len(allc) / 7:.0f} a run over {len(wks)} weeks; "
              f"by re-pick day " + " ".join(f"{c.roi.mean():+.0%}" for c in cut))
    share = np.mean([b.trader.value_counts(normalize=True).iloc[0] for b in days])
    print(f"biggest trader is {share:.0%} of bets")
    # resampled years: 52 random weeks, bets keep their week's order; the edge is shifted by changing every bet's return
    rng, b = np.random.default_rng(1), days[0].sort_values("settled")
    wk = [g.roi.values for _, g in b.groupby("week")]
    print("chance a year hits the stop, and average year's profit without / with it (stopped for good):")
    for edge in (b.roi.mean(), 0., -.05):
        for lim in (300, 400, 500, 600):
            hit, a, s = 0, [], []
            for _ in range(600):
                p = (np.concatenate([wk[i] for i in rng.integers(0, len(wk), 52)]) - b.roi.mean() + edge) * STAKE
                c = np.cumsum(p); under = np.maximum.accumulate(np.maximum(c, 0)) - c >= lim
                a.append(c[-1]); s.append(c[under.argmax()] if under.any() else c[-1]); hit += under.any()
            print(f"  edge {edge:+.0%}, stop ${lim}: hit {hit / 600:.0%} | ${np.mean(a):.0f} / ${np.mean(s):.0f} | worst 5% of years ${np.percentile(a, 5):.0f} / ${np.percentile(s, 5):.0f}")


if __name__ == "__main__":
    main()
