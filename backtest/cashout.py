"""Early cash-out backtest (Dec 21, user: "a bet is pretty certainly going to lose and we can still get a few dollars").

Rule: sell the whole position the first time our side's price falls to X or below. Data: every settled copy in the
US-gated paper books and the real book since Dec 4 (state/fills), with the Polymarket price history (~1-min points)
from our buy to settlement. "saved" = shares x (price at first touch - settle price) - US taker fee; positive on
losers we got something out of, negative on comebacks we cut. Uses traded prices, not the US bid, so it is
optimistic; polytrader/cashout.py logs the real US bids going forward.

python -m backtest.cashout   (Actions: cashout-backtest.yml) -> backtest/cashout_results.csv, backtest/CASHOUT.md
"""
import os
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from polytrader import api, fills, config as C

HERE = os.path.dirname(__file__)
THRESHOLDS = (0.03, 0.05, 0.10, 0.15, 0.20, 0.30)
BOOK_OK = lambda b: b == "real" or b.endswith("_usgate")


def ts(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp())


def copies():
    """One row per settled position: book, token, opened/settled time, shares at settlement, settle price."""
    rows = [r for r in fills.rows() if BOOK_OK(r["book"]) and r["action"] in ("BUY", "SETTLE")]
    opened, out = {}, []
    for r in rows:
        k = (r["book"], r["token_id"])
        if r["action"] == "BUY":
            opened.setdefault(k, r["time_utc"])
        elif k in opened and r["shares"]:
            out.append({"book": r["book"], "live": r["book"] in C.LIVE_BOOKS or r["book"] == "real",
                        "token": r["token_id"], "title": r["title"], "opened": ts(opened.pop(k)),
                        "settled": ts(r["time_utc"]), "shares": float(r["shares"]), "px": float(r["our_price"]),
                        "cost": float(r["usdc"] or 0) - float(r["pnl"] or 0)})
    return pd.DataFrame(out)


def path(token, a, b):
    d = api.get("https://data-api.polymarket.com/v2/prices-history", {"token_id": token, "start": a, "end": b}) or {}
    return [(p["timestamp"], float(p["price"])) for p in d.get("data") or [] if p.get("resolution_seconds", 1)]


def first_touch(h, t):
    """Price at the first point at or below t, or None."""
    return next((p for _, p in h if p <= t + 1e-9), None)


def saved(shares, touch, settle_px):
    if touch is None:
        return 0.0
    return shares * (touch - settle_px) - shares * C.US_TAKER_FEE * touch * (1 - touch)


def main():
    df = copies()
    keys = df[["token", "opened", "settled"]].drop_duplicates()
    with ThreadPoolExecutor(8) as ex:
        hist = dict(zip(map(tuple, keys.values),
                        ex.map(lambda k: path(k[0], int(k[1]) + 60, int(k[2])), keys.values)))
    df["points"] = [len(hist[(r.token, r.opened, r.settled)]) for r in df.itertuples()]
    df = df[df.points > 0].copy()
    for t in THRESHOLDS:
        n = int(t * 100)
        df[f"touch_{n}"] = [first_touch(hist[(r.token, r.opened, r.settled)], t) for r in df.itertuples()]
        df[f"saved_{n}"] = [saved(r.shares, getattr(r, f"touch_{n}"), r.px) for r in df.itertuples()]
    df.to_csv(os.path.join(HERE, "cashout_results.csv"), index=False)
    lines = ["# Early cash-out backtest", "",
             f"{len(df)} settled copies ({df.live.sum()} in the live books + real), "
             f"{pd.Timestamp(df.opened.min(), unit='s'):%b %d} to {pd.Timestamp(df.settled.max(), unit='s'):%b %d}. "
             f"Held to settlement: P&L ${(df.shares * df.px - df.cost).sum():,.0f} on ${df.cost.sum():,.0f}. "
             "Traded prices, not US bids (optimistic).", "",
             "| sell at | sample | triggered | losers saved | winners cut | net $ | net per $100 staked |",
             "|---|---|---|---|---|---|---|"]
    for name, g in (("all", df), ("live", df[df.live])):
        for t in THRESHOLDS:
            n = int(t * 100); s, hit = g[f"saved_{n}"], g[f"touch_{n}"].notna()
            lost, won = hit & (g.px < 0.5), hit & (g.px >= 0.5)
            lines.append(f"| {n}c | {name} {len(g)} | {hit.sum()} | {lost.sum()} (+${s[lost].sum():.0f}) | "
                         f"{won.sum()} ({s[won].sum():+.0f}) | {s.sum():+.0f} | {100 * s.sum() / g.cost.sum():+.2f} |")
    open(os.path.join(HERE, "CASHOUT.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
