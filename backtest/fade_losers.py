"""python -m backtest.fade_losers: bet against traders who keep losing, instead of copying winners.

Each Monday, pick losers from bets settled in the last 120 days, then take the other side of their next week's bets
(skip the last 15 min, one bet per game and bet type). Losing is judged at the trader's own price, before any fee.
The other side's ask isn't saved, so it is bounded: 1 - our ask is the cheapest it can be (the two asks can't add up to
under $1), and `spread` adds the median extra cost seen when two traders bought opposite sides within 2 minutes.
Pass mark, set before the first run: `nightly.verdict` = promising with the spread included, on both files.
"""
import numpy as np
import pandas as pd
from . import engine as E
from .nightly import MAX_ENTRIES, WIDE, verdict

INTL = WIDE.replace("us_copies_wide", "us_copies_intl")
LOOK, MIN_N, LOSS = 120, 50, -0.05


def load(path):
    e = E.drop_postponed(pd.read_csv(path))
    e = e[(e.n120 <= MAX_ENTRIES) & ((e.price - e.us_ask30).abs() <= 0.05 + 1e-9)].copy()   # further off = an empty book (engine.gate)
    e["own"] = e.payout / e.price - 1
    e["settled"] = e.ts + e.hours_before.clip(lower=0) * 3600 + 4 * 3600
    e["sport"], e["mt"] = e.title.str.split().str[0], e.title.str.split().str[1]
    return e.sort_values("ts").reset_index(drop=True)


def fade(e, spread):
    """roi = return per $ on the other side after the fee; fair = the same if the closing price is right."""
    ask = (1 - e.us_ask30 + spread).clip(upper=0.99)
    return e.assign(ask=ask, roi=E.copy_roi(ask, 1 - e.payout), fair=E.copy_roi(ask, 1 - (e.us_ask30 + e.clv_c.astype(float) / 100)))


def pair_costs(e, secs=120):
    """Ask A + ask B - 1 when opposite moneyline sides of a game were bought within `secs` of each other."""
    m = e[e.mt == "ml"][["event", "title", "ts", "us_ask30", "payout"]].sort_values("ts")
    j = pd.merge_asof(m[m.payout == 1], m[m.payout == 0], on="ts", by=["event", "title"], direction="nearest", tolerance=secs).dropna()
    return j.us_ask30_x + j.us_ask30_y - 1


def losers(past, by, t0, blocks=2, worst=None, close=False):
    """Areas with MIN_N+ bets that lost over 5% overall and lost money in every one of `blocks` equal time slices.
    close=True judges by the closing price instead: worse than the close by most."""
    g = past.groupby(by)
    s = g.agg(n=("own", "size"), ret=("own", "mean"), clv=("clv_c", "mean"))
    s = s[s.n >= MIN_N]
    if close:
        return s[s.clv < 0].sort_values("clv").head(worst).index
    slot = ((past.ts - (t0 - LOOK * E.DAY)) * blocks // (LOOK * E.DAY)).rename("slot")
    each = past.groupby([*by, slot]).own.mean().unstack("slot").reindex(s.index)
    s = s[(s.ret < LOSS) & (each < 0).all(axis=1) & (each.notna().sum(axis=1) == blocks)]
    return s.assign(k=s.ret * s.n / (s.n + 100)).sort_values("k").head(worst or len(s)).index


def run(e, by, pick):
    parts = []
    for w in E.weeks_for(e):
        t0 = int(w.timestamp())
        ids = pick(e[(e.settled < t0) & (e.ts >= t0 - LOOK * E.DAY)], by, t0)
        b = e[(e.ts >= t0) & (e.ts < t0 + 7 * E.DAY) & (e.hours_before >= 0.25)]
        b = b[b.set_index(by).index.isin(ids)].drop_duplicates(["event", "title"])
        parts.append(b.assign(week=w.date(), npick=len(ids)))
    return parts


T, TS, TSM = ["trader"], ["trader", "sport"], ["trader", "sport", "mt"]
RULES = {
    "everyone (no picking)": (T, lambda p, by, t0: p.trader.unique()),
    "trader, lost both halves": (T, losers),
    "trader+sport, lost both halves": (TS, losers),
    "trader+sport+bet type, lost both halves": (TSM, losers),
    "trader+sport, lost all 4 months": (TS, lambda p, by, t0: losers(p, by, t0, blocks=4)),
    "trader+sport, 10 worst": (TS, lambda p, by, t0: losers(p, by, t0, worst=10)),
    "trader+sport, 10 worst vs the close": (TS, lambda p, by, t0: losers(p, by, t0, worst=10, close=True)),
}

if __name__ == "__main__":
    wide = load(WIDE)
    c = pair_costs(wide)
    spread = max(float(c.median()), 0)
    print(f"both sides cost ${1 + spread:.3f} (median of {len(c)} pairs, middle half {c.quantile(.25):+.3f} to {c.quantile(.75):+.3f})")
    for name, e in (("US", wide), ("older intl", load(INTL))):
        for rule, (by, pick) in RULES.items():
            if e.clv_c.isna().all() and "close" in rule: continue
            parts = run(e, by, pick)
            best, real = ([fade(p, s) for p in parts] for s in (0, spread))
            f, late, b = E.summarize(real), E.summarize(real[len(real) // 2:]), E.summarize(best)
            print(f"{name:10} {rule:40} picks {f['traders_wk']:6} bets {f['bets']:6} ROI {f['roi']} [{f['lo90']}, {f['hi90']}] "
                  f"late {late['roi']} close {f['fair']} | no spread {b['roi']} | {verdict(f, late)}")
