"""python -m backtest.sector_pause: paper track of the sector pause (Josh, Dec 24). Runs after each `wide=add` data top-up.

Rule, fixed Dec 24 (ideas.csv sector_pause). On the 1st of each month pick every trader + sector pair with 50+ copies and a
return above 0 over the last 365 days, from traders with 100+ pre-game bets who are up at their own prices. A sector is sport +
bet type; a trader's types under 50 are pooled as "<sport> other". One bet a game per bet type. Pause a sector while its last
100 settled bets (paused ones count) are below breakeven, resume after 14 days in a row back above.
Judged on bets after Dec 21 2026 only, at 300+ settled bets with the pause: it must gain by the closing price and beat never pausing.
Writes state/sector_pause.csv (results), state/sector_pause_now.csv (paused sectors), state/sector_pause_picks.csv (frozen picks)."""
import os
import numpy as np
import pandas as pd
from backtest import engine as E

D, START, FIRST = 86400, int(pd.Timestamp("2026-12-22").timestamp()), "2026-12"
WINDOW, WAIT, MIN_PAIR, MIN_TRADER, MAX_BUSY = 100, 14 * D, 50, 100, 6000
STATE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state")
SOCCER = {"acle", "bra", "bun", "epl", "lal", "mls", "sea", "spl", "ucl", "unl", "uru1"}


def pick(copies, raw, t0):
    """{(trader, sector)} from what had settled before t0. copies: bets we could copy; raw: every pre-game bet."""
    past = lambda x: x[(x.settled < t0) & (x.ts >= t0 - 365 * D)]
    own = past(raw).groupby("trader").own.agg(["size", "mean"])
    p = past(copies)
    p = p[p.trader.isin(own.index[(own["size"] >= MIN_TRADER) & (own["mean"] > 0)])]
    big = p.groupby(["trader", "sec"]).ts.transform("size") >= MIN_PAIR
    g = p.assign(pick=p.sec.where(big, p.sport + " other")).groupby(["trader", "pick"]).roi.agg(["size", "mean"])
    g = g[g["size"] >= MIN_PAIR]   # losing pairs are kept as False, so follow() never copies them as "<sport> other"
    return {k: r > 0 for k, r in g["mean"].items()}


def follow(picks, b):
    """The bets in b that the winning pairs made, with their sector."""
    sec = [s if (t, s) in picks else f"{sp} other" for t, s, sp in zip(b.trader, b.sec, b.sport)]
    return b.assign(pick=sec)[[picks.get(k, False) for k in zip(b.trader, sec)]]


def running(settled, roi, ts, window=WINDOW, wait=WAIT):
    """For one sector (results in settling order): is each bet placed at ts allowed? Uses only results settled before ts."""
    c, n = np.concatenate([[0], np.cumsum(roi)]), len(roi)
    cold = np.zeros(n + 1, bool)
    if n >= window: cold[window:] = c[window:] - c[:-window] < -1e-9
    back = np.full(n + 1, -np.inf)   # when the sector last came back above breakeven
    for j in range(1, n + 1): back[j] = settled[j - 1] if cold[j - 1] and not cold[j] else back[j - 1]
    j = np.searchsorted(settled, ts, "left")
    return ~cold[j] & (ts - back[j] >= wait)


def flag(d, now=None):
    """Adds on = not paused when placed. With now, returns {sector: allowed now} instead."""
    on, out = np.ones(len(d), bool), {}
    for s, ix in d.groupby("pick").indices.items():
        o = ix[np.argsort(d.settled.values[ix], kind="stable")]
        ts = d.ts.values[ix] if now is None else np.array([now])
        r = running(d.settled.values[o], d.roi.values[o], ts)
        if now is None: on[ix] = r
        else: out[s] = bool(r[0])
    return d.assign(on=on) if now is None else out


def load():
    path = os.path.join(os.path.dirname(__file__), "us_copies_wide.csv.gz")
    raw = E.drop_postponed(pd.read_csv(path))
    raw["own"], raw["settled"] = raw.payout / raw.price - 1, raw.ts + raw.hours_before.clip(lower=0) * 3600 + 4 * 3600
    e = E.load(path=path)
    e["sport"] = e.sport.where(~e.sport.isin(SOCCER), "soccer")
    e["sec"] = e.sport + " " + e.mt
    return e[e.n120 <= MAX_BUSY].reset_index(drop=True), raw[raw.n120 <= MAX_BUSY]


def months(e):
    a = pd.Timestamp(e.ts.min(), unit="s").normalize() + pd.Timedelta(days=75)
    return pd.date_range(a, pd.Timestamp(e.ts.max(), unit="s"), freq="MS")


def stream(e, raw, frozen):
    """Every winning pair's bets month by month, one a game per bet type. Picks from FIRST on are frozen the first time they are made,
    because a data top-up can add older bets."""
    out = []
    for m in months(e):
        key, t0, t1 = f"{m:%Y-%m}", int(m.timestamp()), int((m + pd.offsets.MonthBegin(1)).timestamp())
        p = frozen.get(key) or pick(e, raw, t0)
        if key >= FIRST: frozen[key] = p
        out.append(follow(p, e[(e.ts >= t0) & (e.ts < t1)]))
    return pd.concat(out).sort_values("ts", kind="stable").drop_duplicates(["event", "title"]).reset_index(drop=True)


def row(rule, b):
    if not len(b): return dict(rule=rule, bets=0)
    need = b.ask + E.FEE * b.ask * (1 - b.ask)
    return dict(rule=rule, bets=len(b), won=round(b.payout.mean() * 100, 1), needed=round(need.mean() * 100, 1),
                roi=round(b.roi.mean() * 100, 1), roi_by_close=round(b.fair.mean() * 100, 1))


def main():
    e, raw = load()
    path = os.path.join(STATE, "sector_pause_picks.csv")
    frozen = {}
    if os.path.exists(path):
        for m, t, s, w in pd.read_csv(path).itertuples(index=False): frozen.setdefault(m, {})[t, s] = bool(w)
    d = flag(stream(e, raw, frozen))
    pd.DataFrame([(m, t, s, int(w)) for m, p in frozen.items() for (t, s), w in p.items()],
                 columns=["month", "trader", "sector", "winning"]).to_csv(path, index=False)
    new = d[d.ts >= START]
    res = pd.DataFrame([row("sector pause", new[new.on]), row("never pause", new), row("skipped by the pause", new[~new.on])])
    res.insert(0, "data_to", f"{pd.Timestamp(e.ts.max(), unit='s'):%Y-%m-%d}")
    res.to_csv(os.path.join(STATE, "sector_pause.csv"), index=False)
    ok = flag(d, now=int(e.ts.max()))
    now = pd.DataFrame([dict(sector=s, paused=not ok[s], last100_roi=round(g.sort_values("settled").roi.tail(WINDOW).mean() * 100, 1), bets=len(g))
                        for s, g in d.groupby("pick")])
    now.to_csv(os.path.join(STATE, "sector_pause_now.csv"), index=False)
    print(res.to_string(index=False)); print(f"{now.paused.sum()} of {len(now)} sectors paused")
    return d


if __name__ == "__main__":
    main()
