"""Conflict rule for the live books (Dec 10, user-approved: 3-point gap, 25% loss cap).

Two kept traders sometimes take opposite sides of the same game (for example HomeRunHazard on the over,
VeryLucky888 on the under). With real money that is one account, so we never hold both sides:

1. A new bet "opposes" a position we already hold in any live book when it is the same event, a different
   kept trader, and either the other outcome of the same market or the other side of a game total (Over/Under).
2. Score both traders by our own copy ROI in that sport and market type (e.g. college basketball totals),
   from settled copies before now, shrunk toward 0 with CONFLICT_RULE["prior_bets"] phantom $10 bets.
3. If the newcomer has CONFLICT_RULE["min_bets"]+ settled copies there and scores at least CONFLICT_RULE["min_gap"] higher, switch: sell what we hold at the bid and
   copy the new bet, unless selling would lock in a loss above CONFLICT_RULE["max_loss"] of its cost.
4. Otherwise skip the new bet.

Replay on the 17 settled conflicts (Dec 3-9): keep both +$23, first bet wins -$37, this rule +$89.
"""
import csv
import os
from collections import defaultdict

from . import api, config as C

_scores = None


def sport_of(event_slug):
    return (event_slug or "?").split("-")[0]


def mtype_of(title):
    t = title or ""
    return "total" if "O/U" in t else "spread" if "Spread" in t else "ml"


def _load_scores():
    """(trader, sport, market type) -> [pnl, basis, closes] from settled copies in each trader's score book."""
    global _scores
    if _scores is not None:
        return _scores
    books = C.CONFLICT_RULE.get("score_books", {})
    _scores = defaultdict(lambda: [0.0, 0.0, 0])
    path = os.path.join(C.STATE, "fills.csv")
    if not os.path.exists(path):
        return _scores
    with open(path, newline="") as fh:
        for f in csv.DictReader(fh):
            if f["action"] not in ("SELL", "SETTLE") or books.get(f["trader"]) != f["book"]:
                continue
            try:
                pnl = float(f["pnl"] or 0)
                basis = float(f["usdc"] or 0) - float(f["fee"] or 0) - pnl
            except ValueError:
                continue
            s = _scores[(f["trader"], sport_of(f["event_slug"]), mtype_of(f["title"]))]
            s[0] += pnl; s[1] += basis; s[2] += 1
    return _scores


def score(trader, sport, mtype):
    pnl, basis, n = _load_scores()[(trader, sport, mtype)]
    k = C.CONFLICT_RULE["prior_bets"] * 10.0
    return pnl / (basis + k), n


def _opposes(tr, p):
    if p.get("event_slug") != tr.get("event_slug"):
        return False
    if p["condition_id"] == tr["condition_id"]:
        return str(p["token_id"]) != str(tr["token_id"])
    if mtype_of(p["title"]) == "total" and mtype_of(tr.get("title")) == "total":
        return {p["outcome"], tr.get("outcome")} == {"Over", "Under"}
    return False


def opposing(pf, trader, tr):
    out = []
    for bname in C.LIVE_BOOKS:
        bk = pf["books"].get(bname)
        if not bk:
            continue
        for pid, p in bk["positions"].items():
            if p["trader"] != trader and p["trader"] in C.LIVE_TRADERS and _opposes(tr, p):
                out.append((bname, pid, p))
    return out


def _exit_estimate(p):
    """What selling the whole position at the bids would return now, after the taker fee."""
    _, bids = api.book(p["token_id"])
    left, proceeds, fee = p["shares"], 0.0, 0.0
    for px, size in bids:
        take = min(size, left)
        proceeds += take * px; fee += take * p["fee_rate"] * px * (1 - px); left -= take
        if left <= 0:
            break
    return proceeds - fee  # any remainder beyond the book counts as worth 0 (conservative)


def decide(pf, bname, trader, tr):
    """Returns (action, note, to_close): action is 'none', 'skip' or 'switch'."""
    if bname not in C.LIVE_BOOKS or trader not in C.LIVE_TRADERS:
        return "none", "", []
    opp = opposing(pf, trader, tr)
    if not opp:
        return "none", "", []
    sport, mt = sport_of(tr.get("event_slug")), mtype_of(tr.get("title"))
    held_by = sorted({p["trader"] for _, _, p in opp})
    s_new, n_new = score(trader, sport, mt)
    s_old = max(score(t, sport, mt)[0] for t in held_by)
    gap = s_new - s_old
    desc = f"{trader} {s_new:+.1%} vs {'/'.join(held_by)} {s_old:+.1%} in {sport} {mt}"
    if n_new < C.CONFLICT_RULE["min_bets"]:
        return "skip", f"conflict: we hold the other side; {trader} has only {n_new} settled {sport} {mt} copies (need {C.CONFLICT_RULE['min_bets']})", []
    if gap < C.CONFLICT_RULE["min_gap"]:
        return "skip", f"conflict: we hold the other side; {desc} (gap {gap * 100:+.1f} pts, need +{C.CONFLICT_RULE['min_gap'] * 100:.0f})", []
    cost = sum(p["cost"] + p["fee"] for _, _, p in opp)
    try:
        value = sum(_exit_estimate(p) for _, _, p in opp)
    except Exception:
        return "skip", f"conflict: no order book to switch; {desc}", []
    if cost - value > C.CONFLICT_RULE["max_loss"] * cost:
        return "skip", f"conflict: switching would lock in ${cost - value:.2f} of ${cost:.2f} (cap {C.CONFLICT_RULE['max_loss']:.0%}); {desc}", []
    return "switch", f"conflict switch: {desc}", opp


def close(pf, bname, pid, note, log_fill, iso, now_ts, fill_sell):
    """Sell a whole position at the bids (used when switching sides)."""
    bk = pf["books"][bname]
    p = bk["positions"].pop(pid)
    proceeds, fee, n2 = fill_sell(p["token_id"], p["shares"], 0.01, p["fee_rate"])
    pnl = proceeds - fee - p["cost"] - p["fee"]
    bk["cash"] += proceeds - fee; bk["fees"] += fee; bk["realized_pnl"] += pnl
    log_fill({"time_utc": iso(now_ts()), "book": bname, "action": "SELL", "trader": p["trader"], "title": p["title"],
              "outcome": p["outcome"], "category": p["category"], "our_price": round(proceeds / p["shares"], 4) if p["shares"] else "",
              "shares": round(p["shares"], 2), "usdc": round(proceeds, 2), "fee": round(fee, 4), "pnl": round(pnl, 2),
              "note": f"{note}. {n2}".strip(), "condition_id": p["condition_id"], "token_id": p["token_id"],
              "event_slug": p.get("event_slug", "")})
    return pnl
