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

from shared import api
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
# Millionaires pool (Dec 3, user: "revamp the users in millionaires ... actively swapping out who we pick"):
# all-time $1M+ traders, re-picked weekly on US-listed bets: 30+ real copies, return > 3%, not losing to the close.
M_MIN_COPIES, M_MIN_RET = 30, 0.03
# Dec 14 (user): score copies on real Polymarket US asks (us_prices.py) instead of the international 30s price.
US_REAL_PRICES = True
if US_REAL_PRICES:  # stage 1's cheap proxy (trader price +1c) disagrees with the US gate: VeryLucky888 is +1.6% on it
    S1_MIN_RET = 0.0  # but +26% on gated US copies, so stage 1 now only drops traders losing at their own price
US_MIN_COPIES, US_MIN_RET = 50, 0.10  # --us scout: 50+ gated US copies in 60 days returning > 10% after the API fee (research/us_wf)
M_MIN_PNL, M_BOARD_N = float(os.environ.get("M_MIN_PNL", 250_000)), 3000
RULE = "return"  # "return": admit by return > 30% or CLV; "clv": admit by CLV only (python -m polytrader.scout --clv)
CLV_MIN_N = 10

# promotion from the tryout book into the main book, on live sandbox results
PROMOTE_MIN_SETTLED = 30
PROMOTE_MIN_ROI = 0.03
DROP_MIN_SETTLED = 20
DROP_MAX_ROI = -0.10

_S = requests.Session()
_S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=32))   # keep one open connection per thread
_S.headers["User-Agent"] = "polytrader-sandbox/0.1"


# Shared on-disk cache for responses that can't change any more (Dec 4: repeat backtests re-downloaded the same
# prices). Used when POLY_CACHE points at a sqlite file, or by default in the project analysis folder (not on GitHub).
import sqlite3, threading, zlib
_CPATH = os.environ.get("POLY_CACHE") or ("/mnt/project-files/polymarket/cache/http.sqlite"
                                          if not os.environ.get("GITHUB_ACTIONS") and os.path.isdir("/mnt/project-files/polymarket/cache") else None)
_CLOCK, _CDB = threading.Lock(), None


def _cache_db():
    global _CDB
    with _CLOCK:  # Dec 14: threads opening it at once raised sqlite SystemError
        if _CDB is None and _CPATH:
            _CDB = sqlite3.connect(_CPATH, check_same_thread=False, timeout=60)
            _CDB.execute("create table if not exists r (k text primary key, v blob)")
    return _CDB


def _final(url, params, data):
    """True if this response is settled history that will never change."""
    p = dict(params or {})
    if url.endswith("/price-history"):  # Polymarket US minute prices
        return float(p.get("timestamp.endTimestamp", 9e12)) < time.time() - 3600
    if url.endswith("/prices-history"):
        return float(p.get("end", p.get("endTs", 9e12))) < time.time() - 3600
    if url == "https://gateway.polymarket.us/v1/events" and "slug" in p:
        evs = (data or {}).get("events") or []
        return bool(evs) and all(e.get("closed") for e in evs)
    return False


def get(url, params=None):
    db = _cache_db()
    key = url + "?" + json.dumps(sorted((params or {}).items()) if isinstance(params, dict) else params, default=str) if db else None
    if db:
        with _CLOCK:
            row = db.execute("select v from r where k=?", (key,)).fetchone()
        if row: return json.loads(zlib.decompress(row[0]))
    data = _get(url, params)
    if db and data is not None and _final(url, params, data):
        with _CLOCK:
            db.execute("insert or replace into r values (?,?)", (key, zlib.compress(json.dumps(data).encode())))
            db.commit()
    return data


def _get(url, params=None):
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
def candidates(all_n=500, all_min=1e6, periods=("all", "month", "week")):
    out = {}
    for period, n, min_pnl in (("all", all_n, all_min), ("month", 500, 0), ("week", 500, 0)):
        if period not in periods: continue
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


US_GW = "https://gateway.polymarket.us/v1/events"
# not useful for copying: crypto up/down, table tennis, ITF/UTR tennis, e-sims, commodities, weather
US_SKIP = re.compile(r"^(setka|itf|ebf|ebb|utr|czechligapro|wtt|gold|silver|wti|natgas|temp|ushr|modus|bskt3x3)")
US_MIN_VOL, US_MIN_BET, US_MIN_EVENTS, US_MAX_WALLETS, MAX_ENTRIES = 20_000, 200, 8, 1500, 1000


def us_events(since_ts, until_ts):
    """All Polymarket US events ending in the window (slug, category). Also fills US_CACHE.
    Stops on an empty page, not a short one: pages of 99 come mid-list and once ended discovery at 3,999 events."""
    a = dt.datetime.fromtimestamp(since_ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    b = dt.datetime.fromtimestamp(until_ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, off = {}, 0
    while True:
        with ThreadPoolExecutor(16) as ex:
            pages = list(ex.map(lambda o: get(US_GW, {"limit": 100, "offset": o, "endDateMin": a, "endDateMax": b}), range(off, off + 4000, 100)))
        for p in pages:
            for e in (p or {}).get("events") or []:
                if e.get("slug"): out[e["slug"]] = e.get("category")
        if any(p is not None and not p.get("events") for p in pages) or off > 600_000: break
        off += 4000
    US_CACHE.update({i: True for s in out for i in api.intl_slugs(s)})
    return out


def us_market_candidates(since_ts, log=print, evs=None):
    """Wallets making $200+ buys in Polymarket US-listed markets ($20k+ volume) that ended since since_ts."""
    import collections
    evs = evs if evs is not None else us_events(since_ts, time.time())
    slugs = sorted({i for s, cat in evs.items() if cat != "crypto" and not US_SKIP.match(s) for i in api.intl_slugs(s)})
    log(f"{len(evs)} US events, {len(slugs)} after dropping crypto/table tennis/e-sims")

    def conds(s):
        d = get(f"{GAMMA}/events", {"slug": s})
        return [(s, m["conditionId"]) for m in (d[0].get("markets") or [] if d else [])
                if m.get("conditionId") and float(m.get("volume") or 0) >= US_MIN_VOL]
    with ThreadPoolExecutor(16) as ex:
        jobs = [j for js in ex.map(conds, slugs) for j in js]
    log(f"{len(jobs)} markets with ${US_MIN_VOL:,}+ volume")

    def big(j):
        d = get(f"{DATA}/trades", {"condition": j[1], "limit": 500, "filter_amount": US_MIN_BET, "filter_type": "CASH", "side": "BUY"}) or {}
        return j[0], {(r["proxy_wallet"], r.get("name") or r.get("pseudonym") or "") for r in d.get("data", [])}
    seen, names = collections.defaultdict(set), {}
    with ThreadPoolExecutor(16) as ex:
        for s, ws in ex.map(big, jobs):
            for w, n in ws:
                seen[w].add(s); names[w] = n or names.get(w, "")
    top = sorted((w for w in seen if len(seen[w]) >= US_MIN_EVENTS), key=lambda w: -len(seen[w]))[:US_MAX_WALLETS]
    log(f"{len(seen)} wallets bet ${US_MIN_BET}+; {len(top)} kept ({US_MIN_EVENTS}+ US events)")
    return [{"wallet": w, "name": names[w] or w[:10], "boards": ["us_markets"]} for w in top]


def entries_for(wallet, since_ts, until_ts=None):
    """First BUY of each outcome token since since_ts (up to until_ts), with the other-side-held flag."""
    fills, cur = [], None
    while True:
        p = {"user": wallet, "limit": 1000, **({"start": int(since_ts), "end": int(until_ts)} if until_ts else {})}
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
        with ThreadPoolExecutor(16) as ex:
            for ms in ex.map(lambda b: get(f"{GAMMA}/markets", [("condition_ids", c) for c in b] + [("closed", closed), ("limit", 100)]), batches):
                for m in ms or []:
                    mk[m["conditionId"]] = {
                        "closed": bool(m.get("closed")), "uma_status": m.get("umaResolutionStatus"),
                        "outcome_prices": m.get("outcomePrices"), "clob_token_ids": m.get("clobTokenIds"),
                        "fee_rate": float((m.get("feeSchedule") or {}).get("rate") or 0) if m.get("feesEnabled") else 0.0,
                        "game_start": m.get("gameStartTime"), "end_date": m.get("endDate"),
                        "closed_time": m.get("closedTime"),
                        "slug": m.get("slug"), "question": m.get("question"), "outcomes": m.get("outcomes")}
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
        for s in api.us_slugs(event_slug):
            d = get("https://gateway.polymarket.us/v1/events", {"slug": s})
            evs = (d or {}).get("events") or []
            US_CACHE[event_slug] = bool(evs and evs[0].get("slug") == s) if d is not None else None
            if US_CACHE[event_slug]: break
    return US_CACHE[event_slug]


def history(token, start, end):
    """[(ts, price)] from data-api v2 prices-history (Dec 10: the CLOB /prices-history endpoint was retired, HTTP 410).
    Points are ~5-minute buckets; the final settlement point (resolution 0) is dropped."""
    d = get(f"{DATA}/prices-history", {"token_id": token, "start": int(start), "end": int(end)})
    return [(p["timestamp"], float(p["price"])) for p in (d or {}).get("data") or [] if p.get("resolution_seconds", 1)]


def price_after(token, ts, delay=None):
    delay = delay or COPY_DELAY_S
    h = history(token, int(ts) - 600, int(ts) + delay + 300)
    if not h: return None
    before = [p for t, p in h if t <= ts + delay]
    return before[-1] if before else h[0][1]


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
        h = [p for t, p in history(e["token_id"], int(gs) - 3 * 3600, int(gs)) if t <= gs]
        CLOSE_CACHE[k] = h[-1] if h else None
    c = CLOSE_CACHE[k]
    # a price near 0 or 1 "before" the listed start means the listed start is wrong (game already decided)
    return None if c is None or not 0.01 < c < 0.99 else 100 * (c - e["price"])


def slice_of(e):
    """Sport (event slug prefix) + bet type, e.g. 'nba total'. Idea 2: copy a trader only where they beat the close."""
    t = str(e.get("title") or "")
    bt = "total" if "O/U" in t else "spread" if t.lower().startswith("spread") else "moneyline"
    return f"{str(e.get('event_slug') or '').split('-')[0]} {bt}"


SLICE_MIN_N = 10
STRONG_MIN_N, STRONG_MIN_C = 20, 2.0  # a trader's "strong market": 20+ entries there with average CLV above 2c


def hold_days(e, m):
    done = ts_of(m.get("closed_time")) or ts_of(m.get("end_date"))
    return max(0.25, (done - e["timestamp"]) / 86400) if done else 1.0


# ---------- scoring ----------
SLICES = {}  # (wallet, sport) -> [gated US copy returns], filled by score()
# Dec 15 (user chose "Add paper book"): backtest/ ideas slices_top10, 13-month walk-forward +7.3% [90%: +1.9, +13.2],
# 35/52 green weeks vs +5.2% for the live top 5. Frozen rule: 30+ copies in that sport, return > 10%, top 10 by
# shrunk return (ret x n / (n + 100)). Paper only; review after 8-12 weeks.
SLICE_MIN_COPIES, SLICE_MIN_RET, SLICE_TOP, SLICE_SHRINK = 30, 0.10, 10, 100


def top_slices(names):
    rows = [(w, sp, len(r), sum(r) / len(r)) for (w, sp), r in SLICES.items() if sp and len(r) >= SLICE_MIN_COPIES]
    rows = [x for x in rows if x[3] > SLICE_MIN_RET]
    rows.sort(key=lambda x: -x[3] * x[2] / (x[2] + SLICE_SHRINK))
    return [{"wallet": w, "name": names.get(w, w[:10]), "sport": sp, "copies": n, "ret": round(m, 4)} for w, sp, n, m in rows[:SLICE_TOP]]
# Dec 4 (user): judge traders without election bets; an edge there only pays every couple of years.
# Dec 4 (user): still follow proven election bettors in election season, judged on election bets only (--elections).
ELECTION = re.compile(r"elect|midterm|senate|\bhouse\b|governor|congress|primary|mayor|ballot|democrat|republican|\bgop\b|uss-|ush-|usse-|usho-|usgub-", re.I)


def is_election(e):
    return bool(ELECTION.search(str(e.get("event_slug") or "")) or ELECTION.search(str(e.get("title") or "")))


def score(entries, mk, as_of, lookback=LOOKBACK_DAYS, replay=True, log=print, return_all=False):
    """entries: list of dicts for many wallets. Returns {wallet: stats} for traders passing both stages."""
    since = as_of - lookback * 86400
    by_w = {}
    for e in entries:
        if not (since <= e["timestamp"] < as_of): continue
        if is_election(e) != (RULE == "election"): continue  # sports and elections are judged separately
        m = mk.get(e["condition_id"])
        if not copyable(e, m): continue
        p = payout(e, m, as_of)
        if p is None: continue
        bp = e["price"] + SLIP
        by_w.setdefault(e["wallet"], []).append({**e, "payout": p, "flat": p / (bp + fee(bp, m["fee_rate"])) - 1})
    if C.US_MODE:  # only bets we could place on Polymarket US
        pre = {w: xs for w, xs in by_w.items() if len(xs) >= MIN_COPIES and sum(x["flat"] for x in xs) / len(xs) > S1_MIN_RET}
        slugs = sorted({x["event_slug"] for xs in pre.values() for x in xs if x.get("event_slug")} - set(US_CACHE))
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(us_listed, slugs))
        by_w = {w: [x for x in xs if US_CACHE.get(x.get("event_slug"))] for w, xs in pre.items()}
    s1 = {w: xs for w, xs in by_w.items() if len(xs) >= MIN_COPIES and sum(x["flat"] for x in xs) / len(xs) > S1_MIN_RET}
    log(f"stage 1: {len(by_w)} traders with resolved copyable entries, {len(s1)} pass")
    if not replay: return {w: {"flat_ret": sum(x["flat"] for x in xs) / len(xs), "copies": len(xs)} for w, xs in s1.items()}
    jobs = [(w, x) for w, xs in s1.items() for x in xs]
    copy_fn = real_copy
    if C.US_MODE and US_REAL_PRICES:  # Dec 14: score on real Polymarket US asks with the live price gate
        from .us_prices import real_copy_us as copy_fn
    with ThreadPoolExecutor(16) as ex:
        res = list(ex.map(lambda j: copy_fn(j[1], mk[j[1]["condition_id"]]), jobs))
    with ThreadPoolExecutor(16) as ex:  # warm the closing-price cache in parallel
        list(ex.map(lambda j: closing_value(j[1], mk[j[1]["condition_id"]]), jobs))
    for (w, x), r in zip(jobs, res):  # Dec 15: per trader x sport gated US copy results (slices book)
        if r[0]:
            SLICES.setdefault((w, str(x.get("event_slug") or "").split("-")[0]), []).append(r[1])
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
        pairs = [(slice_of(x), closing_value(x, mk[x["condition_id"]])) for x in s1[w]]
        clv = [c for _, c in pairs if c is not None]
        by_slice = {}
        for k, c in pairs:
            if c is not None: by_slice.setdefault(k, []).append(c)
        # Dec 4 backtest (slice_backtest.py): in the CLV>2c pool, skipping slices with 10+ past entries and
        # average CLV <= 0 moved next-week ROI from +9.0% to +9.9% and dropped ~7% of bets
        st["skip_slices"] = sorted(k for k, cs in by_slice.items() if len(cs) >= SLICE_MIN_N and sum(cs) / len(cs) <= 0)
        # Dec 10 market-specialist test (usdisc/market_clv.py): traders with CLV > 2c overall AND > 2c in that market
        # (20+ bets) returned +7.7% later vs +3.2% for CLV > 2c overall. Used by books with "strong_slices_only".
        st["strong_slices"] = sorted(k for k, cs in by_slice.items() if len(cs) >= STRONG_MIN_N and sum(cs) / len(cs) > STRONG_MIN_C)
        st["clv_c"] = round(sum(clv) / len(clv), 2) if len(clv) >= CLV_MIN_N else None
        st["clv_n"] = len(clv)
        by_ret = RULE == "return" and n >= S2_MIN_COPIES and fill >= MIN_FILL and mean > S2_MIN_RET and t >= MIN_T
        by_clv = RULE != "millionaire" and st["clv_c"] is not None and st["clv_c"] > CLV_MIN_C and mean > 0
        if RULE == "us":  # Dec 14: admitted on real US copy return alone (same bar as config.AUTO_LIVE)
            by_ret, by_clv = n >= US_MIN_COPIES and mean > US_MIN_RET, False
        if RULE == "millionaire":  # big proven traders: a steady edge on a real sample is enough
            by_ret = n >= M_MIN_COPIES and mean > M_MIN_RET and (st["clv_c"] is None or st["clv_c"] >= 0)
        st["admitted_by"] = ({"millionaire": "$1M+ steady", "us": "US copy return"}.get(RULE, "return>30%")) if by_ret else ("closing line" if by_clv else "")
        if return_all or by_ret or by_clv:
            out[w] = st
    log(f"stage 2 (real prices + closing line): {len(out)} pass")
    return dict(sorted(out.items(), key=lambda kv: -kv[1]["exp_profit_per_day_at_10"])[:MAX_POOL])


# ---------- promotion on live results ----------
def live_results(book):
    """Per-trader settled ROI in a sandbox book, from state/fills.csv."""
    import csv
    from . import fills as F
    res = {}
    if True:
        for r in F.rows():
            if r["book"] != book: continue
            x = res.setdefault(r["trader"], {"cost": 0.0, "pnl": 0.0, "settled": 0})
            if r["action"] == "BUY": x["cost"] += float(r["usdc"] or 0)
            if r["action"] in ("SETTLE", "SELL") and r["pnl"]:
                x["pnl"] += float(r["pnl"]); x["settled"] += r["action"] == "SETTLE"
    return res


# Dec 4 (user chose "make the re-pick stickier"): a trader already in a pool stays unless their longer record
# breaks. Backtest (status_backtest.py): dropping on short slumps cost money; never-drop earned the most.
STICKY_DAYS = 120


def keep_sticky(old_pool, pool, now, log=print):
    """Keep last week's traders who missed this week's cut if their 120-day US-listed record still holds
    (passes stage 1 and has a positive real-price copy return). Adds them to `pool` in place."""
    gone = {w: v for w, v in old_pool.items() if w not in pool}
    if not gone: return
    since = now - STICKY_DAYS * 86400
    with ThreadPoolExecutor(16) as ex:
        ents = [e for es in ex.map(lambda w: entries_for(w, since), list(gone)) for e in es]
    mk = markets(sorted({e["condition_id"] for e in ents}))
    st = score(ents, mk, now, lookback=STICKY_DAYS, return_all=True, log=lambda *a: None)
    for w, v in gone.items():
        x = st.get(w)
        if x and x["ret"] > 0:
            pool[w] = {**v, **{f"long_{k}": x[k] for k in ("copies", "ret", "clv_c")}, "admitted_by": f"kept ({STICKY_DAYS}-day record holds)"}
            log(f"  kept {v['name']}: {STICKY_DAYS}-day copies {x['copies']}, return {x['ret']:+.1%}")
        else:
            log(f"  dropped {v['name']}: {STICKY_DAYS}-day record " + (f"return {x['ret']:+.1%}" if x else "no longer passes"))


def main():
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    cands = candidates()
    log(f"{len(cands)} candidates from the all-time ($1M+), monthly and weekly boards")
    since = now - LOOKBACK_DAYS * 86400
    ents = []
    with ThreadPoolExecutor(16) as ex:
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
    keep_sticky(old.get("pool", {}), pool, now, log)
    promoted = dict(old.get("promoted", {}))
    dropped = dict(old.get("dropped", {}))
    live = live_results("tryout")
    for w, info in list(old.get("pool", {}).items()) + list(pool.items()):
        r = live.get(info["name"])
        if not r or not r["cost"]: continue
        roi = r["pnl"] / r["cost"]
        if r["settled"] >= PROMOTE_MIN_SETTLED and roi >= PROMOTE_MIN_ROI and w not in promoted:
            promoted[w] = {"name": info["name"], "live_roi": round(roi, 4), "settled": r["settled"], "date": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")}
        # live ROI drop (20 settled at -10%) retired Dec 4: in the backtest it was the costliest rule
    for w in dropped: pool.pop(w, None)
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "lookback_days": LOOKBACK_DAYS,
           "pool": pool, "promoted": promoted, "dropped": dropped}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    log(f"pool {len(pool)}, promoted {len(promoted)}, dropped {len(dropped)}")
    for w, s in pool.items():
        log(f"  {s['name'][:20]:20} copies {s['copies']:4}  fill {s['fill']:.0%}  ret {s['ret']:+.1%}  clv {s.get('clv_c')}c  via {s.get('admitted_by')}  $/day@10 {s['exp_profit_per_day_at_10']:.2f}")


def main_clv():
    """Closing-line scout (run side by side with main()): leaderboard + US-market candidates, admitted by CLV > 2c.
    Writes state/scout_clv.json, which feeds the clv_tryout books."""
    global RULE
    RULE = "clv"
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    since = now - LOOKBACK_DAYS * 86400
    cands = {c["wallet"]: c for c in candidates()}
    for c in us_market_candidates(since, log=log):
        cands.setdefault(c["wallet"], c)
    log(f"{len(cands)} candidates (boards + US markets)")
    ents = []
    with ThreadPoolExecutor(16) as ex:
        for i, es in enumerate(ex.map(lambda w: entries_for(w, since), list(cands))):
            if len(es) <= MAX_ENTRIES: ents += es  # skip bots / market makers
            if i % 200 == 0: log(i, len(ents))
    mk = markets(sorted({e["condition_id"] for e in ents}))
    log(f"{len(ents)} entries, {len(mk)} markets")
    passed = score(ents, mk, now, log=log)
    path = os.path.join(C.STATE, "scout_clv.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    pool = {w: {"name": cands[w]["name"], "boards": cands[w]["boards"], **st,
                "first_scouted": old.get("pool", {}).get(w, {}).get("first_scouted", today)} for w, st in passed.items()}
    keep_sticky(old.get("pool", {}), pool, now, log)
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "rule": f"CLV > {CLV_MIN_C}c on {CLV_MIN_N}+ pre-game entries, positive real copy return",
           "lookback_days": LOOKBACK_DAYS, "pool": pool, "live": live_results("clv_tryout")}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    sl = top_slices({w: c["name"] for w, c in cands.items()})
    with open(os.path.join(C.STATE, "scout_slices.json"), "w") as f:
        json.dump({"updated_utc": out["updated_utc"], "rule": f"trader x sport: {SLICE_MIN_COPIES}+ gated US copies in "
                   f"{LOOKBACK_DAYS}d, return > {SLICE_MIN_RET:.0%}, top {SLICE_TOP} by shrunk return", "slices": sl}, f, indent=1)
    log(f"slices: " + ", ".join(f"{x['name'][:14]} {x['sport']} {x['ret']:+.0%}" for x in sl))
    log(f"pool {len(pool)}")
    for w, s in pool.items():
        log(f"  {s['name'][:20]:20} copies {s['copies']:4}  ret {s['ret']:+.1%}  clv {s.get('clv_c')}c  $/day@10 {s['exp_profit_per_day_at_10']:.2f}")


def main_us():
    """Dec 14 (user: find more US traders, judge on US prices): wider US-market discovery ($100+ buys, up to 3,000
    wallets) plus the boards, admitted only on real Polymarket US copy return (30+ gated copies, > 4%).
    Writes state/scout_us.json, which feeds the us_usgate live book."""
    global RULE, US_MIN_BET, US_MAX_WALLETS, S1_MIN_RET, MAX_ENTRIES
    RULE, US_MIN_BET, US_MAX_WALLETS, S1_MIN_RET = "us", 100, 3000, 0.0
    MAX_ENTRIES = 3000  # Dec 22: 1,000 dropped K00ldr4g0n (1,090 entries, +20% on 255 copies) from the live traders
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    since = now - LOOKBACK_DAYS * 86400
    cands = {c["wallet"]: c for c in candidates()}
    for c in us_market_candidates(since, log=log):
        cands.setdefault(c["wallet"], c)
    log(f"{len(cands)} candidates (boards + US markets)")
    ents = []
    with ThreadPoolExecutor(16) as ex:
        for i, es in enumerate(ex.map(lambda w: entries_for(w, since), list(cands))):
            if len(es) <= MAX_ENTRIES: ents += es
            else: log(f"skipped {es[0]['wallet']}: {len(es)} entries, over the {MAX_ENTRIES} cap")
            if i % 500 == 0: log(i, len(ents))
    mk = markets(sorted({e["condition_id"] for e in ents}))
    log(f"{len(ents)} entries, {len(mk)} markets")
    passed = score(ents, mk, now, log=log)
    path = os.path.join(C.STATE, "scout_us.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    pool = {w: {"name": cands[w]["name"], "boards": cands[w].get("boards", []), **st,
                "first_scouted": old.get("pool", {}).get(w, {}).get("first_scouted", today)} for w, st in passed.items()}
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
           "rule": f"{US_MIN_COPIES}+ copies on real Polymarket US asks (price gate, API fee) in {LOOKBACK_DAYS}d, return > {US_MIN_RET:.0%}",
           "lookback_days": LOOKBACK_DAYS, "pool": pool,
           "previous": {w: v["name"] for w, v in old.get("pool", {}).items() if w not in pool}}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    sl = top_slices({w: c["name"] for w, c in cands.items()})
    with open(os.path.join(C.STATE, "scout_slices.json"), "w") as f:
        json.dump({"updated_utc": out["updated_utc"], "rule": f"trader x sport: {SLICE_MIN_COPIES}+ gated US copies in "
                   f"{LOOKBACK_DAYS}d, return > {SLICE_MIN_RET:.0%}, top {SLICE_TOP} by shrunk return", "slices": sl}, f, indent=1)
    log(f"slices: " + ", ".join(f"{x['name'][:14]} {x['sport']} {x['ret']:+.0%}" for x in sl))
    log(f"pool {len(pool)}")
    for w, s in pool.items():
        log(f"  {s['name'][:20]:20} copies {s['copies']:4}  ret {s['ret']:+.1%}  clv {s.get('clv_c')}c  $/day@10 {s['exp_profit_per_day_at_10']:.2f}")


PAIR_DAYS, PAIR_MIN_COPIES, PAIR_MIN_RET, PAIR_TOP, PAIR_MAX_ENTRIES = 120, 50, 0.05, 5, 6000
SPORT_MIN_SCORE = 0.10   # shrunk return a trader needs in a sport; a sport where nobody has it is skipped


def pick_pairs(copies, names):
    """copies: {(wallet, sport): [return per copy, oldest game first]} -> three pick lists, best first by return shrunk toward 0 by 100 breakeven
    copies: "pairs" (top 5 overall), "sports" (top 5 in each sport with a score of 10%+), "both" (either, once each).
    last50 = average of the latest 50 copies: recorded only, to score a cold-streak pause later (archive/ideas.csv loss_limits_pause)."""
    rows = [(w, sp, len(r), sum(r) / len(r)) for (w, sp), r in copies.items() if len(r) >= PAIR_MIN_COPIES]
    score = lambda x: x[3] * x[2] / (x[2] + SLICE_SHRINK)
    rows = sorted((x for x in rows if x[3] > PAIR_MIN_RET), key=lambda x: -score(x))
    good, sports = [x for x in rows if score(x) >= SPORT_MIN_SCORE], []
    for x in good:
        if sum(y[1] == x[1] for y in sports) < PAIR_TOP: sports.append(x)
    pairs = rows[:PAIR_TOP]
    fmt = lambda xs: [{"wallet": w, "name": names.get(w, w[:10]), "sport": sp, "copies": n, "ret": round(m, 4),
                       "last50": round(sum(copies[w, sp][-50:]) / 50, 4)} for w, sp, n, m in xs]
    return {"pairs": fmt(pairs), "sports": fmt(sports), "both": fmt([x for x in rows if x in pairs or x in sports])}


def pick_close(gains, names):
    """gains: {(wallet, sport): [(cents the close beat our ask or None, fee in cents)]} -> the 5 pairs that beat the closing price by most,
    with 50+ copies and more than the fee on average (backtest/queue/done/clv_pairs_top5.py)."""
    rows = []
    for (w, sp), g in gains.items():
        c = [x for x, _ in g if x is not None]
        if len(g) >= PAIR_MIN_COPIES and c and sum(c) / len(c) > sum(f for _, f in g) / len(g):
            rows.append({"wallet": w, "name": names.get(w, w[:10]), "sport": sp, "copies": len(g), "clv_c": round(sum(c) / len(c), 2)})
    return sorted(rows, key=lambda x: -x["clv_c"])[:PAIR_TOP]


def main_pairs():
    """Who the pairs, sports, both and close paper books copy: trader + sport pairs over 120 days, scored like backtest/ (archive/ideas.csv
    wide_pool_rules, sport_gate, clv_vs_profit_picks). Writes state/scout_{pairs,sports,both,close}.json."""
    global US_MIN_BET, US_MAX_WALLETS, FILL_CAP
    from .us_prices import close_gain, real_copy_us
    US_MIN_BET, US_MAX_WALLETS, FILL_CAP = 100, 3000, 50_000
    now = time.time()
    since = now - PAIR_DAYS * 86400
    log = lambda *a: print(*a, flush=True)
    names = {c["wallet"]: c["name"] for c in candidates() + us_market_candidates(since, log=log, evs=us_events(since, now))}
    ents = []
    with ThreadPoolExecutor(16) as ex:
        for es in ex.map(lambda w: entries_for(w, since), list(names)):
            if len(es) <= PAIR_MAX_ENTRIES: ents += es
            else: log(f"skipped {es[0]['wallet']}: {len(es)} entries, over the {PAIR_MAX_ENTRIES} cap")
    mk, by = markets(sorted({e["condition_id"] for e in ents})), {}
    for e in ents:
        m, sp = mk.get(e["condition_id"]), str(e.get("event_slug") or "").split("-")[0]
        if not sp or is_election(e) or not copyable(e, m) or ts_of((m or {}).get("game_start")) is None: continue
        p = payout(e, m, now)
        if p is not None: by.setdefault((e["wallet"], sp), []).append({**e, "payout": p})
    jobs = [(k, e) for k, es in by.items() if len(es) >= PAIR_MIN_COPIES for e in es]
    jobs.sort(key=lambda j: ts_of(mk[j[1]["condition_id"]]["game_start"]))   # oldest game first, for last50
    log(f"{len(ents)} entries, {len(jobs)} to price on Polymarket US")
    copies, filled, gains = {}, [], {}
    with ThreadPoolExecutor(16) as ex:
        for (k, e), (ok, ret) in zip(jobs, ex.map(lambda j: real_copy_us(j[1], mk[j[1]["condition_id"]]), jobs)):
            if ok: copies.setdefault(k, []).append(ret); filled.append((k, e))
        filled = [j for j in filled if len(copies[j[0]]) >= PAIR_MIN_COPIES]
        for (k, _), g in zip(filled, ex.map(lambda j: close_gain(j[1], mk[j[1]["condition_id"]]), filled)): gains.setdefault(k, []).append(g)
    picks = pick_pairs(copies, names) | {"close": pick_close(gains, names)}
    if not picks["pairs"]: raise SystemExit("no pair passes: keeping the old picks")
    rule = f"trader x sport: {PAIR_MIN_COPIES}+ gated US copies in {PAIR_DAYS}d, by shrunk return: "
    for k, what in (("pairs", f"top {PAIR_TOP} over {PAIR_MIN_RET:.0%}"), ("sports", f"top {PAIR_TOP} per sport, score {SPORT_MIN_SCORE:.0%}+"),
                    ("both", "pairs or sports, once each"),
                    ("close", f"top {PAIR_TOP} by cents gained on the closing price, more than the fee")):
        log(f"{k}: " + ", ".join(f"{x['name'][:16]} {x['sport']} " + (f"{x['clv_c']:+.1f}c" if k == "close" else f"{x['ret']:+.0%}") + f" on {x['copies']}" for x in picks[k]))
        with open(os.path.join(C.STATE, f"scout_{k}.json"), "w") as f:
            json.dump({"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "lookback_days": PAIR_DAYS,
                       "rule": (rule.replace(", by shrunk return", "") if k == "close" else rule) + what, "slices": picks[k]}, f, indent=1)


def main_millionaires():
    """All-time $1M+ traders re-picked weekly on US-listed bets. Writes state/scout_millionaires.json (millionaires books)."""
    global RULE
    RULE = "millionaire"
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    since = now - LOOKBACK_DAYS * 86400
    cands = {c["wallet"]: c for c in candidates(all_n=M_BOARD_N, all_min=M_MIN_PNL, periods=("all",))}
    log(f"{len(cands)} all-time ${M_MIN_PNL:,.0f}+ candidates")
    ents = []
    with ThreadPoolExecutor(16) as ex:
        for es in ex.map(lambda w: entries_for(w, since), list(cands)):
            ents += es
    mk = markets(sorted({e["condition_id"] for e in ents}))
    log(f"{len(ents)} entries, {len(mk)} markets")
    passed = score(ents, mk, now, log=log)
    path = os.path.join(C.STATE, "scout_millionaires.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    pool = {w: {"name": cands[w]["name"], **st, "first_scouted": old.get("pool", {}).get(w, {}).get("first_scouted", today)} for w, st in passed.items()}
    keep_sticky(old.get("pool", {}), pool, now, log)
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
           "rule": f"all-time $1M+, {M_MIN_COPIES}+ US-listed copies in {LOOKBACK_DAYS}d, real copy return > {M_MIN_RET:.0%}, CLV >= 0",
           "pool": pool, "previous": {w: v["name"] for w, v in old.get("pool", {}).items() if w not in pool},
           "live": live_results("millionaires")}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    sl = top_slices({w: c["name"] for w, c in cands.items()})
    with open(os.path.join(C.STATE, "scout_slices.json"), "w") as f:
        json.dump({"updated_utc": out["updated_utc"], "rule": f"trader x sport: {SLICE_MIN_COPIES}+ gated US copies in "
                   f"{LOOKBACK_DAYS}d, return > {SLICE_MIN_RET:.0%}, top {SLICE_TOP} by shrunk return", "slices": sl}, f, indent=1)
    log(f"slices: " + ", ".join(f"{x['name'][:14]} {x['sport']} {x['ret']:+.0%}" for x in sl))
    log(f"pool {len(pool)}")
    for w, s in pool.items():
        log(f"  {s['name'][:20]:20} copies {s['copies']:4}  ret {s['ret']:+.1%}  clv {s.get('clv_c')}c  $/day@10 {s['exp_profit_per_day_at_10']:.2f}")


E_LOOKBACK_DAYS, E_MIN_COPIES, E_MIN_RET, E_MIN_EVENTS = 730, 10, 0.05, 3


def main_elections():
    """Election specialists, judged on election bets only over 2 years. Writes state/scout_elections.json
    (elections book, which copies their election bets only)."""
    global RULE, MIN_COPIES, S1_MIN_RET, US_MIN_EVENTS
    RULE, MIN_COPIES, S1_MIN_RET, US_MIN_EVENTS = "election", E_MIN_COPIES, E_MIN_RET, E_MIN_EVENTS
    now = time.time()
    log = lambda *a: print(*a, flush=True)
    since = now - E_LOOKBACK_DAYS * 86400
    pol = {}
    for a in range(int(since), int(now), 60 * 86400):  # the gateway returns nothing for very long date ranges
        pol.update({s: c for s, c in us_events(a, min(now, a + 60 * 86400)).items()
                    if c == "politics" and is_election({"event_slug": s})})
    log(f"{len(pol)} US election events in {E_LOOKBACK_DAYS} days")
    cands = {c["wallet"]: c for c in us_market_candidates(since, log, evs=pol)}
    ents = []
    with ThreadPoolExecutor(16) as ex:
        for es in ex.map(lambda w: entries_for(w, since), list(cands)):
            ents += [e for e in es if is_election(e)]
    mk = markets(sorted({e["condition_id"] for e in ents}))
    log(f"{len(ents)} election entries, {len(mk)} markets")
    passed = score(ents, mk, now, lookback=E_LOOKBACK_DAYS, replay=False, log=log)
    path = os.path.join(C.STATE, "scout_elections.json")
    old = json.load(open(path)) if os.path.exists(path) else {}
    pool = dict(sorted(({w: {"name": cands[w]["name"], "copies": st["copies"], "ret": round(st["flat_ret"], 4)}
                         for w, st in passed.items()}).items(), key=lambda kv: -kv[1]["ret"] * kv[1]["copies"])[:MAX_POOL])
    out = {"updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
           "rule": f"US election bets only, {E_MIN_COPIES}+ copies in {E_LOOKBACK_DAYS}d, return > {E_MIN_RET:.0%} at trader price +1c + fee",
           "pool": pool, "previous": {w: v["name"] for w, v in old.get("pool", {}).items() if w not in pool},
           "live": live_results("elections")}
    with open(path, "w") as f: json.dump(out, f, indent=1)
    sl = top_slices({w: c["name"] for w, c in cands.items()})
    with open(os.path.join(C.STATE, "scout_slices.json"), "w") as f:
        json.dump({"updated_utc": out["updated_utc"], "rule": f"trader x sport: {SLICE_MIN_COPIES}+ gated US copies in "
                   f"{LOOKBACK_DAYS}d, return > {SLICE_MIN_RET:.0%}, top {SLICE_TOP} by shrunk return", "slices": sl}, f, indent=1)
    log(f"slices: " + ", ".join(f"{x['name'][:14]} {x['sport']} {x['ret']:+.0%}" for x in sl))
    log(f"pool {len(pool)}")
    for w, v in pool.items():
        log(f"  {v['name'][:20]:20} copies {v['copies']:4}  ret {v['ret']:+.1%}")


if __name__ == "__main__":
    import sys
    main_elections() if "--elections" in sys.argv else main_pairs() if "--pairs" in sys.argv else main_us() if "--us" in sys.argv else main_clv() if "--clv" in sys.argv else main_millionaires() if "--millionaires" in sys.argv else main()
