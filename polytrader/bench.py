"""Idea 3 (Dec 4): bench a trader whose recent bets lose to the closing line.

Every pre-game sports BUY we see from a watched trader is logged once (state/clv_signals.csv) with their
price and the game start. After the game starts we look up the last market price before kickoff (the
"close"). CLV = close - their price. If a trader's last BENCH_N signals average below BENCH_MIN_C cents,
books with "bench": True skip their new bets until the average recovers. Signals keep being logged while
a trader is benched, so the bench lifts by itself when they start beating the close again.
"""
import csv
import datetime as dt
import os
import re
import time

from shared import api
from . import config as C

PATH = os.path.join(C.STATE, "clv_signals.csv")
FIELDS = ["wallet", "trader", "token_id", "condition_id", "time_utc", "price", "game_start_ts", "close", "clv_c"]
BENCH_N = 15
BENCH_MIN_C = 0.0
LOOKUPS_PER_CYCLE = 60
_rows = None


def _load():
    global _rows
    if _rows is None:
        _rows = {}
        if os.path.exists(PATH):
            with open(PATH) as f:
                for r in csv.DictReader(f):
                    _rows[(r["wallet"], r["token_id"])] = r
    return _rows


def _save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(sorted(_load().values(), key=lambda r: float(r["game_start_ts"])))
    os.replace(tmp, PATH)


def parse_start(gs):
    try:
        gs = (gs or "").replace(" ", "T").replace("Z", "+00:00")
        if re.search(r"[+-]\d\d$", gs): gs += ":00"
        return dt.datetime.fromisoformat(gs).timestamp()
    except ValueError:
        return None


def record(wallet, trader, tr, game_start):
    """Log a trader's first pre-game BUY of an outcome (called for every watched trade, any book)."""
    start = parse_start(game_start)
    if start is None or tr["timestamp"] >= start or not (0.15 <= tr["price"] <= 0.85): return
    key = (wallet, str(tr["token_id"]))
    rows = _load()
    if key in rows: return
    rows[key] = {"wallet": wallet, "trader": trader, "token_id": key[1], "condition_id": tr["condition_id"],
                 "time_utc": dt.datetime.fromtimestamp(tr["timestamp"], dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
                 "price": tr["price"], "game_start_ts": int(start), "close": "", "clv_c": ""}


def update_closes():
    """Fill in closing prices for games that have started (a few dozen lookups per cycle)."""
    now, done = time.time(), 0
    for r in _load().values():
        if r["close"] != "" or float(r["game_start_ts"]) > now - 60: continue
        gs = int(float(r["game_start_ts"]))
        # Dec 10: CLOB /prices-history was retired (410); data-api v2 serves ~5-min price buckets
        d = api.get("https://data-api.polymarket.com/v2/prices-history",
                    {"token_id": r["token_id"], "start": gs - 3 * 3600, "end": gs}) or {}
        h = [p for p in d.get("data") or [] if p.get("resolution_seconds", 1) and p["timestamp"] <= gs]
        if h and 0.01 < float(h[-1]["price"]) < 0.99:
            r["close"] = h[-1]["price"]; r["clv_c"] = round(100 * (float(h[-1]["price"]) - float(r["price"])), 2)
        elif h:  # already settled at the listed start time: the listed start is wrong, so no usable close
            r["close"] = "none"
        elif now - gs > 86400:
            r["close"] = "none"
        done += 1
        if done >= LOOKUPS_PER_CYCLE: break
    _save()


def recent_clv(wallet):
    xs = [r for r in _load().values() if r["wallet"] == wallet and r["clv_c"] not in ("", None)]
    xs.sort(key=lambda r: float(r["game_start_ts"]))
    xs = xs[-BENCH_N:]
    return (sum(float(r["clv_c"]) for r in xs) / len(xs), len(xs)) if xs else (None, 0)


def is_benched(wallet):
    avg, n = recent_clv(wallet)
    return n >= BENCH_N and avg < BENCH_MIN_C, avg, n
