"""Shared backtest engine: weekly walk-forward of copy-trading ideas on real Polymarket US prices.

Data (us_copies.csv.gz): taken, pre-game, one-sided, 15-85c entries of the 1,068-wallet US pool (Sep 1-Dec 4, 2026),
each matched to its Polymarket US market with the US ask 30s and 60s after the trader's fill (research/us_wf).
python -m backtest.pull_history rebuilds it from Nov 2025 (first US events) in GitHub Actions.
A copy happens only if the US ask is at or below the trader's price (live gate) and pays the US API taker fee.
"""
import os
import numpy as np
import pandas as pd

FEE = 0.0695            # US API taker fee rate, no rebate (Dec 14 standard)
DATA = os.path.join(os.path.dirname(__file__), "us_copies.csv.gz")
DAY = 86400
POOL_N, POOL_DAYS = 50, 120   # pull_history.pickable: a trader + sport is in the file only if it reaches this many bets in this many days
WEEKS = None   # set by load(): Mondays from 30 days after the data starts to the last full week


def weeks_for(e, warmup_days=30):
    a = pd.Timestamp(e.ts.min() + warmup_days * DAY, unit="s", tz="UTC").normalize()
    a += pd.Timedelta(days=(7 - a.weekday()) % 7)
    b = pd.Timestamp(e.ts.max() - 7 * DAY, unit="s", tz="UTC")
    return pd.date_range(a, b, freq="7D")


def copy_roi(ask, payout):
    """Return per $ of a copy bought at the US ask plus the taker fee."""
    return payout / (ask + FEE * ask * (1 - ask)) - 1


def drop_postponed(e, min_bets=5, gap_days=3):
    """Drop bets on postponed games. Gamma moves game_start to the makeup date, so bets placed before the original date
    look weeks early (Dec 15 check: 22 games, 571 rows, -34% as copies). Sign: within an event, a cluster of min_bets+
    bets followed by a gap_days+ gap that ends gap_days+ before the listed start."""
    e = e.sort_values(["event", "ts"])
    cl = (e.groupby("event").ts.diff() > gap_days * DAY).groupby(e.event).cumsum()
    g = e.groupby([e.event, cl])
    gs = e.ts + e.hours_before * 3600
    bad = (g.ts.transform("size") >= min_bets) & (gs - g.ts.transform("max") > gap_days * DAY)
    return e[~bad].sort_index()


def known_since(e):
    """When each row's trader + sport had really reached POOL_N bets in POOL_DAYS (inf = never). Before that it is in the file only
    because of bets made later, and losers quit first: first 10 bets beat the close by 1.6c, bets after the 50th by 0.0c (Dec 27)."""
    k = [e.trader, e.title.str.split().str[0]]
    ts = e.ts.sort_values()
    ok = ts - ts.groupby([x.reindex(ts.index) for x in k]).shift(POOL_N - 1) <= POOL_DAYS * DAY
    return ts.where(ok).reindex(e.index).groupby(k).transform("min").fillna(np.inf)


SWITCH = pd.Timestamp("2026-05-21 18:30").timestamp()   # UTC, when the US minute history went from start-of-minute to end-of-minute prices


def first_quote_after(d):
    """Make us_ask30 the first US price after the trade. Before SWITCH, for trades in seconds 0-29 of a minute, the saved one is from
    before the trade, so use us_ask60 (1-60s after). Later rows are already 31-90s after. The other side's ask was saved at 30s only:
    move it opposite to ours (approximate). The closing price clv_c implies stays the same. Evidence: ideas.csv `audit_price_timing`."""
    if "us_ask60" not in d: return d
    move = (d.us_ask60 - d.us_ask30).where(d.ts < SWITCH, 0.0)
    fix = {"us_ask30": d.us_ask30 + move}
    if "us_opp30" in d: fix["us_opp30"] = d.us_opp30 - move
    if "clv_c" in d: fix["clv_c"] = d.clv_c.astype(float) - move * 100
    return d.assign(**fix)


def read_copies(path):
    """A saved copies file with postponed games dropped and entry prices fixed. New scripts should read the data through this."""
    return first_quote_after(drop_postponed(pd.read_csv(path)))


def gate(e):
    """Live price gate, minus asks more than 5c under the trader's price: 75% of those are exactly 50c (empty book) and most of
    the rest look like the other side's price, so nobody could buy them (Dec 22: 1,118 rows, +49% to +134% as copies)."""
    gap = e.price - e.ask
    return (gap >= -1e-9) & (gap <= 0.05 + 1e-9)   # False when the ask is missing


def load(delay=30, path=DATA):
    e = drop_postponed(pd.read_csv(path))
    e["known"] = known_since(e)   # on every row, before the gate
    e["ask"] = e[f"us_ask{delay}"]
    e = e[gate(e)].copy()
    e["roi"] = copy_roi(e.ask, e.payout)
    e["fair"] = copy_roi(e.ask, e.us_ask30 + e.clv_c.astype(float) / 100) if "clv_c" in e else np.nan   # return if the closing price is right: far less luck than roi
    e["settled"] = e.ts + e.hours_before.clip(lower=0) * 3600 + 4 * 3600   # result known ~4h after kickoff
    e["sport"], e["mt"] = e.title.str.split().str[0], e.title.str.split().str[1]
    global WEEKS
    WEEKS = weeks_for(e)
    return e.reset_index(drop=True)


def trailing_stats(p, by="trader"):
    s = p.groupby(by).agg(n=("roi", "size"), ret=("roi", "mean"), clv=("clv_c", "mean"),
                                fee_c=("ask", lambda a: (FEE * a * (1 - a)).mean() * 100))
    s["shrunk"] = s.ret * s.n / (s.n + 100)   # return shrunk toward 0 by 100 phantom breakeven bets
    return s


def walk_forward(e, select, bet=None, look=60, weeks=None, by="trader"):
    """Each Monday t0: select(trailing stats of copies settled before t0 within `look` days) -> traders.
    Copy their bets placed in [t0, t0+7d), keeping only rows where bet(rows, e) is True.
    by=["trader", "sport"] picks trader x sport slices instead of whole traders."""
    parts = []
    for w in (weeks if weeks is not None else weeks_for(e)):
        t0 = int(w.timestamp())
        past = e[(e.settled < t0) & (e.ts >= t0 - look * DAY) & (e.known <= t0)]
        picks = list(select(trailing_stats(past, by)))
        b = e[(e.ts >= t0) & (e.ts < t0 + 7 * DAY) & (e.known <= e.ts)]
        b = b[b.trader.isin(picks)] if by == "trader" else b[b.set_index(by).index.isin(picks)]
        if bet is not None and len(b):
            b = b[bet(b, e)]
        parts.append(b.assign(week=w.date(), npick=len(picks)))
    return parts


def summarize(parts, seed=1):
    b = pd.concat(parts)
    wk = b.groupby("week").roi.agg(["sum", "size"]).reindex([p.week.iloc[0] for p in parts if len(p)])
    out = dict(traders_wk=round(np.mean([p.npick.iloc[0] if len(p) else 0 for p in parts]), 1), bets=len(b),
               roi=None, lo90=None, hi90=None, fair=None, pnl10=round(b.roi.sum() * 10), green=f"{(wk['sum'] > 0).sum()}/{len(parts)}")
    if len(b):
        rng = np.random.default_rng(seed)
        boot = [wk.iloc[i]["sum"].sum() / wk.iloc[i]["size"].sum() for i in rng.integers(0, len(wk), (1000, len(wk)))]
        out.update(roi=round(b.roi.mean() * 100, 2), lo90=round(np.percentile(boot, 5) * 100, 1),
                   hi90=round(np.percentile(boot, 95) * 100, 1))
        if "fair" in b and b.fair.notna().any():
            out["fair"] = round(b.fair.mean() * 100, 2)
    return out


# ---- reusable pieces for ideas -------------------------------------------------------------------------------
def bar(n=0, ret=-9, clv=None, net_clv=None, top=None, rank="ret"):
    """Selection: n+ trailing copies, return > ret, optional CLV / net-CLV floors, then the `top` best by `rank`."""
    def sel(s):
        k = s[(s.n >= n) & (s.ret > ret)]
        if clv is not None:
            k = k[k.clv > clv]
        if net_clv is not None:   # clv_c is measured from our own ask, so the copy delay is already in it
            k = k[k.clv - k.fee_c > net_clv]
        if top:
            k = k.sort_values(rank, ascending=False).head(top)
        return k.index
    return sel


def min_minutes_before(m):
    return lambda b, e: b.hours_before >= m / 60


def price_band(lo, hi):
    return lambda b, e: b.price.between(lo, hi)


def both(*fs):
    return lambda b, e: np.logical_and.reduce([f(b, e) for f in fs])


def last_k_pause(k=50, below=0.0):
    """Skip a bet while the trader's last k copies settled before it average below `below` (live-pause candidate)."""
    def f(b, e):
        keep = np.ones(len(b), bool)
        for t, g in b.groupby("trader"):
            h = e[e.trader == t].sort_values("settled")
            cs = np.concatenate([[0], h.roi.cumsum().values])
            j = np.searchsorted(h.settled.values, g.ts.values, side="left")   # copies settled before the bet
            last = np.where(j >= k, (cs[j] - cs[np.maximum(j - k, 0)]) / k, np.inf)
            keep[b.index.get_indexer(g.index)] = last >= below
        return keep
    return f
