"""Weekly trader scout: find traders whose bets we can copy profitably, measured on real market prices.

Pipeline (all point-in-time as of `as_of`):
 1. Candidates: all-time board ($1M+), monthly and weekly top 500.
 2. Their entries over the lookback window: first BUY of each outcome token, 15-85c, not in-game,
    and not in a market where they already held the other side.
 3. Stage 1 (cheap): resolved entries copied at their price +1c + taker fee. Keep >= MIN_COPIES with mean > S1_MIN_RET.
 4. Stage 2 (real prices): replay each entry on the minute price history COPY_DELAY_S later (+half-cent
    spread, skip outside -3c/+2c). Keep filled >= S2_MIN_COPIES and mean > S2_MIN_RET (30%).
 5. Rank by expected profit per day at our stake (copies/day x mean return), and report return per
    30 days of capital locked up (shorter bets recycle money faster).

Live: `python -m polytrader.scout` writes state/scout.json (the tryout pool) and updates promotions.
The same functions are used by the offline backtest, which passes saved data and a past `as_of`.
"""
import datetime as dt
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from . import config as C

DATA = "https://data-api.polymarket.com/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

LOOKBACK_DAYS = 60
FILL_CAP = 20_000          # fills per wallet; very high-frequency wallets get truncated
MIN_COPIES = 20
S1_MIN_RET = 0.03
# Dec 2 backtest (scout_backtest.py): only an extreme past copyable return persisted out of sample.
# Past real return > 30% (10+ filled copies) -> next 30 days +16.6%, positive at all 3 test dates.
S2_MIN_RET = 0.30
S2_MIN_COPIES = 10
MIN_FILL = 0.0
MIN_T = 0.0
COPY_DELAY_S = 30  # the sandbox copies ~20-30s after a trade since Dec 3 (was 150)
SPREAD = 0.005
SLIP = 0.01
MAX_POOL = 25

# Idea 3 (Dec 3 study, clv_consensus_study.py): closing line value = market price just before the game
# minus the trader's price, on pre-game sports entries. Past CLV predicted next-month copy returns better
# than past return did (rank corr 0.46 vs 0.24). Also admit traders with CLV > 2c on 10+ entries
# (positive real copy return required): +9.7% next month broadly, +10.4% on US-listed bets (small sample).
CLV_MIN_C = 2.0
CLV_MIN_N = 10

# promotion from the tryout book into the main book, on live sandbox results
PROMOTE_MIN_SETTLED = 30
PROMOTE_MIN_ROI = 0.03
DROP_MIN_SETTLED = 20
DROP_MAX_ROI = -0.10

_S = requests.Session()
_S.headers["User-Agent"] = "polytrader-sandbox/0.1"


def get(url, params=None):
    for i in range(7):
        try:
            r = _S.get(url, params=params, timeout=40)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** i); continue
            r.raise_for_status(); return r.json()
        except requests.RequestException:
            time.sleep(2 ** i)
    return None


# ---------- data ----------
def candidates():
    out = {}
    for period, n, min_pnl in (("all", 500, 1e6), ("month", 500, 0), ("week", 500, 0)):
        rows, cur = [], None
        while len(rows) < n:
            p = {"time_period": period, "limit": 500, "order_by": "PNL"}
            if cur: p["cursor"] = cur
            d = get(f"{DATA}/leaderboard", p) or {}
            rows += d.get("data", [])
            if not d.get("pagination", {}).get("has_more"): break
            cur = d["pagination"]["next_cursor"]
        for r in rows[:n]:
            if r["pnl"] > min_pnl:
                out.setdefault(r["user_id"], {"wallet": r["user_id"], "name": r.get("user_name") or r["user_id"][:10], "boards": []})
                out[r["user_id"]]["boards"].append(period)
    return list(out.values())


def entries_for(wallet, since_ts):
    """First BUY of each outcome token since since_ts, with the other-side-held flag."""
    fills, cur = [], None
    while True:
        p = {"user": wallet, "limit": 1000}
        if cur: p["cursor"] = cur
        d = get(f"{DATA}/trades", p) or {}
        rows = d.get("data", [])
        fills += [r for r in rows if r["timestamp"] >= since_ts]
        if len(fills) >= FILL_CAP or not rows or rows[-1]["timestamp"] < since_ts or not d.get("pagination", {}).get("has_more"):
            break
        cur = d["pagination"]["next_cursor"]
    fills.sort(key=lambda r: r["timestamp"])
    seen, held, out = set(), {}, []
    for r in fills:
        if r["side"] != "BUY" or r["token_id"] in seen: continue
        seen.add(r["token_id"])
        c = r["condition_id"]
        other = any(t != r["token_id"] for t in held.get(c, ()))
        held.setdefault(c, set()).add(r["token_id"])
        out.append({"wallet": wallet, "timestamp": r["timestamp"], "condition_id": c, "token_id": r["token_id"],
                    "price": r["price"], "other_side_held": other, "title": r.get("title"), "event_slug": r.get("event_slug")})
    return out


def markets(conds):
    mk = {}
    for closed in ("true", "false"):
        todo = [c for c in conds if c not in mk]
        batches = [todo[i:i + 40] for i in range(0, len(todo), 40)]
        with ThreadPoolExecutor(8) as ex:
            for ms in ex.map(lambda b: get(f"{GAMMA}/markets", [("condition_ids", c) for c in b] + [("closed", closed), ("limit", 100)]), batches):
                for m in ms or []:
                    mk[m["conditionId"]] = {
                        "closed": bool(m.get("closed")), "uma_status": m.get("umaResolutionStatus"),
                        "outcome_prices": m.get("outcomePrices"), "clob_token_ids": m.get("clobTokenIds"),
                        "fee_rate": float((m.get("feeSchedule") or {}).get("rate") or 0) if m.get("feesEnabled") else 0.0,
                        "game_start": m.get("gameStartTime"), "end_date": m.get("endDate"),
                        "closed_time": m.get("closedTime")}
    return mk


def ts_of(s):
    if not s: return None
    s = str(s).replace(" ", "T").replace("Z", "+00:00")
    if re.search(r"[+-]\d\d$", s): s += ":00"
    try:
        t = dt.datetime.fromisoformat(s)
        return (t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)).timestamp()
    except ValueError:
        return None


def payout(e, m, as_of):
    """0/1 payout if the market had resolved by as_of (closed time, else end date, must be before as_of)."""
    if not m or not m["closed"]: return None
    done = ts_of(m.get("closed_time")) or ts_of(m.get("end_date"))
    if done is None or done > as_of: return None
    try:
        toks = json.loads(m["clob_token_ids"]); px = [float(x) for x in json.loads(m["outcome_prices"])]
        p = px[toks.index(e["token_id"])]
    except (TypeError, ValueError, KeyError):
        return None
    return p if p in (0.0, 1.0) or m.get("uma_status") == "resolved" else None


def copyable(e, m):
    if not (0.15 <= e["price"] <= 0.85) or e["other_side_held"]: return False
    gs = ts_of((m or {}).get("game_start"))
    return not (gs is not None and e["timestamp"] >= gs)


def fee(px, rate):
    if C.US_MODE:
        rate = C.US_TAKER_FEE  # Polymarket US API taker fee, every market
    return rate * px * (1 - px)


US_CACHE = {}


def us_listed(event_slug):
    """Is this event listed on Polymarket US? (event slugs are shared; closed events are returned too)"""
    if not event_slug: return False
    if event_slug not in US_CACHE:
        d = get("https://gateway.polymarket.us/v1/events", {"slug": event_slug})
        evs = (d or {}).get("events") or []
        US_CACHE[event_slug] = bool(evs and evs[0].get("slug") == event_slug) if d is not None else None
    return US_CACHE[event_slug]


def price_after(token, ts, delay=None):
    delay = delay or COPY_DELAY_S
    d = get(f"{CLOB}/prices-history", {"market": token, "startTs": int(ts) - 60, "endTs": int(ts) + delay + 300, "fidelity": 1})
    h = (d or {}).get("history") or []
    if not h: return None
    before = [p for p in h if p["t"] <= ts + delay]
    return (before[-1] if before else h[0])["p"]


PRICE_CACHE = {}


def real_copy(e, m, delay=None):
    delay = delay or COPY_DELAY_S
    """(filled, return) for one entry on real prices. Needs e['payout']."""
    k = (e["token_id"], int(e["timestamp"]), delay)
    if k not in PRICE_CACHE:
        PRICE_CACHE[k] = price_after(e["token_id"], e["timestamp"], delay)
    p = PRICE_CACHE[k]
    if p is None: return None, None
    px = p + SPREAD
    if not (e["price"] - 0.03 <= px <= e["price"] + 0.02): return False, None
    return True, e["payout"] / (px + fee(px, m["fee_rate"])) - 1


CLOSE_CACHE = {}


def closing_value(e, m):
    """Cents the market moved toward the trader by game start (pre-game sports entries only), else None."""
    gs = ts_of((m or {}).get("game_start"))
    if gs is None or e["timestamp"] >= gs: return None
    k = (e["token_id"], int(gs))
    if k not in CLOSE_CACHE:
        d = get(f"{CLOB}/prices-history", {"market": e["token_id"], "startTs": int(gs) - 3 * 3600, "endTs": int(gs), "fidelity": 1})
        h = (d or {}).get("history") or []
        CLOSE_CACHE[k] = h[-1]["p"] if h else None
    c = CLOSE_CACHE[k]
    return None if c is None else 100 * (c - e["price"])


def hold_days(e, m):
    done = ts_of(m.get("closed_time")) or ts_of(m.get("end_date"))
    return max(0.25, (done - e["timestamp"]) / 86400) if done else 1.0


# ---------- scoring ----------
def score(entries, mk, as_of, lookback=LOOKBACK_DAYS, replay=True, log=print, return_all=False):
    """entries: list of dicts for many wallets. Returns {wallet: stats} for traders passing both stages."""
    since = as_of - lookback * 86400
    by_w = {}
    for e in entries:
        if not (since <= e["timestamp"] < as_of): continue
        m = mk.get(e["condition_id"])
        if not copyable(e, m): continue
        p = payout(e, m, as_of)
        if p is None: continue
        bp = e["price"] + SLIP
        by_w.setdefault(e["wallet"], []).append({**e, "payout": p, "flat": p / (bp + fee(bp, m["fee_rate"])) - 1})
    if C.US_MODE:  # only bets we could place on Polymarket US
        pre = {w: xs for w, xs in by_w.items() if len(xs) >= MIN_COPIES and sum(x["flat"] for x in xs) / len(xs) > S1_MIN_RET}
        slugs = sorted({x["event_slug"] for xs in pre.values() for x in xs if x.get("event_slug")} - set(US_CACHE))
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(us_listed, slugs))
        by_w = {w: [x for x in xs if US_CACHE.get(x.get("event_slug"))] for w, xs in pre.items()}
    s1 = {w: xs for w, xs in by_w.items() if len(xs) >= MIN_COPIES and sum(x["flat"] for x in xs) / len(xs) > S1_MIN_RET}
    log(f"stage 1: {len(by_w)} traders with resolved copyable entries, {len(s1)} pass")
    if not replay: return {w: {"flat_ret": sum(x["flat"] for x in xs) / len(xs), "copies": len(xs)} for w, xs in s1.items()}
    jobs = [(w, x) for w, xs in s1.items() for x in xs]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda j: real_copy(j[1], mk[j[1]["condition_id"]]), jobs))
    with ThreadPoolExecutor(8) as ex:  # warm the closing-price cache in parallel
        list(ex.map(lambda j: closing_value(j[1], mk[j[1]["condition_id"]]), jobs))
    out = {}
    for w in s1:
        rs = [(r, j[1]) for j, r in zip(jobs, res) if j[0] == w and r[0] is not None]
        if not rs: continue
        rets = [(r[1], x) for r, x in rs if r[0]]
        n = len(rets)
        if n < 2: continue
        mean = sum(r for r, _ in rets) / n
        sd = math.sqrt(sum((r - mean) ** 2 for r, _ in rets) / max(1, n - 1)) or 1e-9
        t = mean / (sd / math.sqrt(n))
        fill = n / len(rs)
        dd = sum(hold_days(x, mk[x["condition_id"]]) for _, x in rets)
        st = {"copies": n, "fill": round(fill, 2), "ret": round(mean, 4), "t": round(t, 2),
              "per_day": round(n / lookback, 2), "ret_per_30d": round(30 * sum(r for r, _ in rets) / dd, 4),
              "exp_profit_per_day_at_10": round(10 * mean * n / lookback, 2),
              "flat_ret": round(sum(x["flat"] for x in s1[w]) / len(s1[w]), 4)}
        clv = [c for c in (closing_value(x, mk[x["condition_id"]]) for x in s1[w]) if c is not None]
        st["clv_c"] = round(sum(clv) / len(clv), 2) if len(clv) >= CLV_MIN_N else None
        st["clv_n"] = len(clv)
        by_ret = n >= S2_MIN_COPIES and fill >= MIN_FILL and mean > S2_MIN_RET and t >= MIN_T
        by_clv = st["clv_c"] is not None and st["clv_c"] > CLV_MIN_C and mean > 0
        st["admitted_by"] = "return>30%" if by_ret else ("closing line" if by_clv else "")
        if return_all or by_ret or by_clv:
            out[w] = st
    log(f"stage 2 (real prices + closing line): {len(out)} pass")
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["exp_profit_per_day_at_10"])[:MAX_POOL])


# ---------- promotion on live results ----------
def live_results(book):
    """Per-trader settled ROI in a sandbox book, from state/fills.csv."""
    import csv
    path = os.path.join(C.STATE, "fills.csv")
    res = {}
    if not os.path.exists(path): return res
    with open(path) as f:
        for r in csv.DictReader(f):
            if r["book"] != book: continue
            x = res.setdefault(r["trader"], {"cost": 0.0, "pnl": 0.0, "settled": 0})
            if r["action"] == "BUY": x["cost"] += float(r["usdc"] or 0)
            if r["action"] in ("SETTLE", "SELL") and r["pnl"]:
                x["pnl"] += float(r["pnl"]); x["settled"] += r["action"] == "SETTLE"
    return res


def main():
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    cands = candidates()
    log(f"{len(cands)} candidates from the all-time ($1M+), monthly and weekly boards")
    since = now - LOOKBACK_DAYS * 86400
    ents = []
    with ThreadPoolExecutor(8) as ex:
        for i, es in enumerate(ex.map(lambda c: entries_for(c["wallet"], since), cands)):
            ents += es
            if i % 100 == 0: log(i, len(ents))
    mk = markets(sorted({e["condition_id"] for e in ents}))
    log(f"{len(ents)} entries, {len(mk)} markets")
    passed = score(ents, mk, now, log=log)
    names = {c["wallet"]: c["name"] for c in cands}
    boards = {c["wallet"]: c["boards"] for c in cands}

    path = os.path.join(C.STATE, "scout.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    pool = {w: {"name": names[w], "boards": boards[w], **st, "first_scouted": old.get("pool", {}).get(w, {}).get("first_scouted", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))}
            for w, st in passed.items()}
    promoted = dict(old.get("promoted", {}))
    dropped = dict(old.get("dropped", {}))
    live = live_results("tryout")
    for w, info in list(old.get("pool", {}).items()) + list(pool.items()):
        r = live.get(info["name"])
        if not r or not r["cost"]: continue
        roi = r["pnl"] / r["cost"]
        if r["settled"] >= PROMOTE_MIN_SETTLED and roi >= PROMOTE_MIN_ROI and w not in promoted:
            promoted[w] = {"name": info["name"], "live_roi": round(roi, 4), "settled": r["settled"], "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")}
        if r["settled"] >= DROP_MIN_SETTLED and roi <= DROP_MAX_ROI:
            dropped[w] = {"name": info["name"], "live_roi": round(roi, 4), "settled": r["settled"], "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")}
            pool.pop(w, None); promoted.pop(w, None)
    for w in dropped: pool.pop(w, None)
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "lookback_days": LOOKBACK_DAYS,
           "pool": pool, "promoted": promoted, "dropped": dropped}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    log(f"pool {len(pool)}, promoted {len(promoted)}, dropped {len(dropped)}")
    for w, s in pool.items():
        log(f"  {s['name'][:20]:20} copies {s['copies']:4}  fill {s['fill']:.0%}  ret {s['ret']:+.1%}  clv {s.get('clv_c')}c  via {s.get('admitted_by')}  $/day@10 {s['exp_profit_per_day_at_10']:.2f}")


if __name__ == "__main__":
    main()
