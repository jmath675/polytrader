"""Conviction sizing (Dec 14 research, user: "keep it separate as a research book").
Stake x clamp(trader's USDC on this outcome in its first 30s / their median first-30s stake, 0.5, 2).
Backtest (taken trades of the kept traders, real US prices, Sep 26-Dec 9): flat $10 +4.4% vs sized +6.9%."""
import os, json, time, statistics
from shared import api
from . import config as C

WINDOW_S, LO, HI, LOOKBACK_D = 30, 0.5, 2.0, 30
PATH = os.path.join(C.STATE, "conviction.json")   # wallet -> {"median": usd, "n": outcomes, "utc": ...}


def first_stakes(rows, window=WINDOW_S):
    """token -> (first buy ts, USDC bought in the first `window` seconds), from taker trade rows."""
    first, usd = {}, {}
    for r in sorted((r for r in rows if r.get("side") == "BUY"), key=lambda r: r["timestamp"]):
        t = str(r["token_id"]); first.setdefault(t, r["timestamp"])
        if r["timestamp"] <= first[t] + window:
            usd[t] = usd.get(t, 0.0) + float(r["size"]) * float(r["price"])
    return {t: (first[t], usd[t]) for t in first}


def multiplier(stake_usd, median):
    if not stake_usd or not median: return 1.0
    return max(LO, min(HI, stake_usd / median))


def _medians():
    try: return json.load(open(PATH))
    except (OSError, ValueError): return {}


def median_for(wallet):
    """Trader's median first-30s stake over the last 30 days; refreshed once a day."""
    w, m = wallet.lower(), _medians()
    hit = m.get(w)
    if hit and "mean" in hit and time.time() - hit.get("ts", 0) < 86400: return hit["median"]
    cut = time.time() - LOOKBACK_D * 86400
    rows = api.paged("trades", {"user": wallet, "limit": 1000}, stop=lambda r: r["timestamp"] < cut, max_rows=60000)
    st = [u for _, u in first_stakes(rows).values() if u > 0]
    med = statistics.median(st) if len(st) >= 20 else None
    m[w] = {"median": med, "mean": statistics.mean(st) if med else None, "n": len(st), "ts": time.time(), "utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime())}
    with open(PATH, "w") as fh: json.dump(m, fh, indent=1)
    return med


def dollar_multiplier(stake_usd, means, cap=5.0):
    """Dec 22: the trader's own dollars over the average first stake of everyone the book follows, capped."""
    means = [a for a in means if a]
    return min(cap, stake_usd / statistics.mean(means)) if stake_usd and means else 1.0


def mean_for(wallet):
    median_for(wallet)   # refreshes the saved row when it is a day old
    return _medians()[wallet.lower()]["mean"]


def size(wallet, token, trade_ts):
    """(multiplier, trader's first-30s USDC, their median). Uses the taker rows is_taker_fill already fetched."""
    rows = [r for r in api.taker_rows(wallet) if str(r["token_id"]) == str(token) and r["timestamp"] >= trade_ts - WINDOW_S]
    _, usd = first_stakes(rows).get(str(token), (None, 0.0))
    med = median_for(wallet)
    return multiplier(usd, med), usd, med
