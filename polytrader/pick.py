"""Weekly: choose which traders the 'consistent' book copies.

Rule (validated in the walk-forward backtest): over the last 45 days a trader must have
>=20 settled bets, <=30 bets/day, >=70% profitable weeks, >3% return on cost, and no
single bet making up more than half their profit. Losing bets left unredeemed on ended
markets are counted as losses.
"""
import datetime as dt
import json
import os
from collections import defaultdict

from shared import api
from . import config as C


def score_wallet(wallet, now):
    cutoff = (now - dt.timedelta(days=C.LOOKBACK_DAYS)).timestamp()
    cap = C.MAX_BETS_PER_DAY * C.LOOKBACK_DAYS + 1
    closed = api.paged("positions", {"user": wallet, "status": "CLOSED", "sort_by": "TIMESTAMP", "limit": 500},
                       stop=lambda r: (r.get("last_event_at") or 0) < cutoff, max_rows=cap)
    if len(closed) >= cap:
        return None  # high-frequency: not copyable
    opn = api.paged("positions", {"user": wallet, "sort_by": "TIMESTAMP", "limit": 500},
                    stop=lambda r: (r.get("last_event_at") or 0) < cutoff, max_rows=cap)
    bets = []
    for p in closed:
        cost = (p.get("total_size") or 0) * (p.get("avg_price") or 0)
        bets.append((p["last_event_at"], p.get("realized_pnl") or 0.0, cost))
    for p in opn:
        end = (p.get("end_date") or "9999")[:10]
        if end < (now - dt.timedelta(days=2)).strftime("%Y-%m-%d") and end >= dt.datetime.fromtimestamp(cutoff, dt.timezone.utc).strftime("%Y-%m-%d"):
            cost = (p.get("total_size") or 0) * (p.get("avg_price") or 0)
            ts = dt.datetime.fromisoformat(end).replace(tzinfo=dt.timezone.utc).timestamp()
            bets.append((ts, (p.get("current_value") or 0) - cost, cost))
    bets = [b for b in bets if b[2] >= 1.0]  # drop dust / zero-cost positions (rewards, merges)
    if len(bets) < C.MIN_BETS:
        return None
    pnl = sum(b[1] for b in bets)
    cost = sum(b[2] for b in bets)
    weeks = defaultdict(float)
    for ts, x, _ in bets:
        weeks[dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%G-W%V")] += x
    s = {
        "bets": len(bets),
        "bets_per_day": round(len(bets) / C.LOOKBACK_DAYS, 1),
        "pnl": round(pnl, 0),
        "return_on_cost": round(pnl / cost, 4) if cost > 0 else 0,
        "pct_weeks_positive": round(sum(v > 0 for v in weeks.values()) / len(weeks), 2),
        "top1_share": round(max(b[1] for b in bets) / pnl, 3) if pnl > 0 else 1.0,
        
    }
    s["passes"] = (s["bets_per_day"] <= C.MAX_BETS_PER_DAY and s["pct_weeks_positive"] >= C.MIN_PCT_WEEKS_POSITIVE
                   and C.MIN_RETURN_ON_COST < s["return_on_cost"] <= 3.0 and s["top1_share"] < C.MAX_TOP1_SHARE)
    s["score"] = round(s["pct_weeks_positive"] * 40 + min(max(s["return_on_cost"], -0.1), 0.2) * 100
                       - min(s["top1_share"], 1) * 20, 2)
    return s


def main():
    now = dt.datetime.now(dt.timezone.utc)
    names = {}
    for period in ("week", "month"):
        for r in api.leaderboard(period, C.CANDIDATES_PER_BOARD):
            names[r["user_id"]] = r["user_name"]
    print(f"{len(names)} candidates")
    results = {}
    for i, (w, n) in enumerate(names.items(), 1):
        try:
            s = score_wallet(w, now)
        except Exception as e:  # keep going on one bad wallet
            print(f"  {n}: error {e}")
            continue
        if s:
            results[w] = {"name": n, **s}
        if i % 50 == 0:
            print(f"  scored {i}/{len(names)}")
    passing = sorted((w for w in results if results[w]["passes"]), key=lambda w: -results[w]["score"])
    chosen = passing[:C.MAX_TRADERS]
    out = {"updated_utc": now.strftime("%Y-%m-%d %H:%M"), "rule": {
        k: getattr(C, k) for k in ("LOOKBACK_DAYS", "MIN_BETS", "MAX_BETS_PER_DAY", "MIN_PCT_WEEKS_POSITIVE",
                                   "MIN_RETURN_ON_COST", "MAX_TOP1_SHARE", "MAX_TRADERS")},
        "wallets": {w: results[w]["name"] for w in chosen},
        "wallets_all": {w: results[w]["name"] for w in passing[:50]},
        "stats": {w: results[w] for w in chosen}}
    os.makedirs(C.STATE, exist_ok=True)
    with open(os.path.join(C.STATE, "watchlist.json"), "w") as f:
        json.dump(out, f, indent=1)
    with open(os.path.join(C.STATE, "candidates_scored.json"), "w") as f:
        json.dump(results, f, indent=1)
    print(f"{len(passing)} passed; watching {len(chosen)}: " + ", ".join(out["wallets"].values()))


if __name__ == "__main__":
    main()
