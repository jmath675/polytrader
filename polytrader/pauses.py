"""Shadow log of trader-pause rules for the live books (Dec 10, user: "keep track of information on pausing traders").
Nothing here skips a bet. For every copy a live book makes, state/pause_log.csv records whether each candidate pause
rule would have paused that trader at that moment, so we can later compare the bets a rule would have skipped with
the ones it would have kept. state/pause_state.json holds each trader's current state and when it last changed.

Rules tracked (Dec 4 status_grid.py on the 180-day pool, never pausing = +4.95% / $2,435):
  last50_lt0   pause while the trader's last 50 closed copies have ROI < 0%    (best ROI: +6.83%, $2,093)
  last50_lt-5  pause while the trader's last 50 closed copies have ROI < -5%   (+6.36%, $2,221)
  hot_week     HomeRunHazard only: trailing 7-day P&L above $210k (already live in hrh_usgate)
Closed copies = SELL/SETTLE rows of the live books (LIVE_BOOKS) in state/fills.csv, newest 50 per trader."""
import csv
import json
import os
from collections import defaultdict

from . import config as C

RULES = {"last50_lt0": 0.0, "last50_lt-5": -0.05}
WINDOW = 50
LOG = os.path.join(C.STATE, "pause_log.csv")
STATE = os.path.join(C.STATE, "pause_state.json")
FIELDS = ["time_utc", "book", "trader", "event", "title", "outcome", "token_id", "trader_price", "closed_n", "last50_roi"] \
    + [f"pause_{r}" for r in RULES] + ["hot_7d_pnl", "pause_hot_week"]
_seq = None


def _closes():
    """trader -> [(time, pnl, basis)] of closed copies in the live books, oldest first (read once per run)."""
    global _seq
    if _seq is not None:
        return _seq
    _seq = defaultdict(list)
    path = os.path.join(C.STATE, "fills.csv")
    if os.path.exists(path):
        with open(path, newline="") as fh:
            for f in csv.DictReader(fh):
                if f["action"] not in ("SELL", "SETTLE") or f["book"] not in C.LIVE_BOOKS:
                    continue
                try:
                    pnl = float(f["pnl"] or 0)
                    basis = float(f["usdc"] or 0) - float(f["fee"] or 0) - pnl
                except ValueError:
                    continue
                _seq[f["trader"]].append((f["time_utc"], pnl, basis))
    for v in _seq.values():
        v.sort()
    return _seq


def note_close(trader, time_utc, pnl, basis):
    """Keep the in-memory sequence current within a run (call after a live-book SELL/SETTLE)."""
    if _seq is not None:
        _seq[trader].append((time_utc, pnl, basis))


def last_roi(trader):
    s = _closes().get(trader, [])[-WINDOW:]
    basis = sum(b for _, _, b in s)
    return len(s), (sum(p for _, p, _ in s) / basis if basis > 0 else None)


def record(book, trader, base, hot_pnl=None):
    """Called when a live book copies a bet. Logs each rule's verdict and any change of state."""
    if book not in C.LIVE_BOOKS:
        return
    n, roi = last_roi(trader)
    full = n >= WINDOW and roi is not None
    verdict = {r: bool(full and roi < cut) for r, cut in RULES.items()}
    hot_cut = (C.BOOKS.get(book) or {}).get("hot_7d_pnl")
    hot = bool(hot_cut and hot_pnl is not None and hot_pnl > hot_cut)
    row = {"time_utc": base["time_utc"], "book": book, "trader": trader, "event": base.get("event_slug", ""),
           "title": base.get("title", ""), "outcome": base.get("outcome", ""), "token_id": base.get("token_id", ""),
           "trader_price": base.get("trader_price", ""), "closed_n": n,
           "last50_roi": "" if roi is None else round(roi, 4), "hot_7d_pnl": "" if hot_pnl is None else round(hot_pnl),
           "pause_hot_week": hot, **{f"pause_{r}": v for r, v in verdict.items()}}
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    try:
        st = json.load(open(STATE))
    except (OSError, ValueError):
        st = {}
    t = st.setdefault(trader, {})
    for r, v in verdict.items():
        cur = t.get(r) or {}
        if cur.get("paused") != v:
            t[r] = {"paused": v, "since_utc": base["time_utc"], "roi_at_change": row["last50_roi"], "closed_n": n,
                    "changes": cur.get("changes", 0) + (1 if cur else 0)}
    t["last50_roi"], t["closed_n"], t["updated_utc"] = row["last50_roi"], n, base["time_utc"]
    with open(STATE, "w") as fh:
        json.dump(st, fh, indent=1, sort_keys=True)
