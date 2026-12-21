"""Dec 21 (user: "start tracking early cash-outs in the live books"): research only, sells nothing.

Each full cycle, read the Polymarket US best bid for our side of every open bet in the live books (and the real
book). The position keeps its lowest and highest bid, and the bid the first time it fell to each threshold
(a stop-loss trigger). At settlement one row goes to state/cashout.csv. "saved_X" is what selling at that first
touch would have changed vs holding: positive on losers we got a few dollars out of, negative on comebacks.
"""
import csv
import os

import requests

from . import config as C

GW = "https://gateway.polymarket.us"
THRESHOLDS = (0.05, 0.10, 0.15, 0.20, 0.30)
CSV = os.path.join(C.STATE, "cashout.csv")
FIELDS = ["time_utc", "book", "trader", "title", "outcome", "us_slug", "long", "opened_utc", "shares", "cost",
          "settle_px", "pnl_hold", "checks", "bid_min", "bid_max", "bid_last"] + \
         [f"{k}_{int(t * 100)}" for t in THRESHOLDS for k in ("bid", "qty", "saved")]


def books():
    return (*C.LIVE_BOOKS, "real", "real_dry")


def our_bid(bbo, long):
    """(price we could sell our side at now, shares bid there) from a US BBO; (None, 0) if no bid."""
    if long:
        q, qty = bbo.get("bestBid"), bbo.get("bidShares")
        px = float(q["value"]) if q else None
    else:  # selling NO = buying YES back at the ask
        q, qty = bbo.get("bestAsk"), bbo.get("askShares")
        px = 1 - float(q["value"]) if q else None
    return px, float(qty or 0) if px is not None else 0.0


def observe(p, px, qty):
    """Update a position's cash-out stats with one bid reading."""
    p["co_checks"] = p.get("co_checks", 0) + 1
    if px is None:
        return
    p["co_last"] = px
    p["co_min"] = min(p.get("co_min", px), px)
    p["co_max"] = max(p.get("co_max", px), px)
    hit = p.setdefault("co_hit", {})
    for t in THRESHOLDS:
        k = f"{t:.2f}"
        if k not in hit and px <= t + 1e-9:
            hit[k] = [round(px, 4), round(qty, 2)]


def _slug(p, real):
    """US slug and side for a position. Paper copies made before Dec 21 borrow them from the real copy (same id)."""
    if p.get("us_slug"):
        return p["us_slug"], p.get("long", p.get("us_long", True))
    r = real.get(p.get("_pid"), {})
    return r.get("us_slug"), r.get("long", True)


def track(pf, get=requests.get):
    """One reading per open live-book position (one BBO call per US market)."""
    real = pf["books"].get("real", {}).get("positions", {})
    seen = {}
    for b in books():
        for pid, p in pf["books"].get(b, {}).get("positions", {}).items():
            slug, long = _slug({**p, "_pid": pid}, real)
            if not slug:
                continue
            if slug not in seen:
                try:
                    seen[slug] = get(f"{GW}/v1/markets/{slug}/bbo", timeout=10).json()["marketData"]
                except Exception as e:
                    print(f"cashout bbo {slug}: {type(e).__name__}")
                    seen[slug] = None
            if seen[slug] is not None:
                p.setdefault("us_slug", slug)
                if "long" not in p:
                    p["us_long"] = long
                observe(p, *our_bid(seen[slug], long))


def row(book, p, px, now):
    """The settlement row for one position (px = settle price of our side, 0 or 1)."""
    sh = p["shares"]
    r = {"time_utc": now, "book": book, "trader": p.get("trader"), "title": p.get("title"), "outcome": p.get("outcome"),
         "us_slug": p.get("us_slug", ""), "long": p.get("long", p.get("us_long", "")), "opened_utc": p.get("opened_utc"),
         "shares": round(sh, 2), "cost": round(p["cost"] + p["fee"], 2), "settle_px": px,
         "pnl_hold": round(sh * px - p["cost"] - p["fee"], 2), "checks": p.get("co_checks", 0),
         "bid_min": p.get("co_min", ""), "bid_max": p.get("co_max", ""), "bid_last": p.get("co_last", "")}
    for t in THRESHOLDS:
        n = int(t * 100)
        hit = p.get("co_hit", {}).get(f"{t:.2f}")
        if hit:
            bid, qty = hit
            fill = min(sh, qty)  # only the shares bid at that price; the rest held to settlement
            fee = C.US_TAKER_FEE * bid * (1 - bid) * fill
            r.update({f"bid_{n}": bid, f"qty_{n}": qty, f"saved_{n}": round(fill * (bid - px) - fee, 2)})
    return r


def on_settle(book, p, px, now):
    if book not in books() or not p.get("co_checks"):
        return
    new = not os.path.exists(CSV)
    with open(CSV, "a", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        if new:
            w.writeheader()
        w.writerow(row(book, p, px, now))
