"""Esports price gap: buy a LoL / CS2 match winner on Polymarket US when its ask is 2-5c below what someone just paid ($100+) on
international Polymarket. Built from raw data, not from us_copies_wide, as a separate check of that file's result.
python -m backtest.esports_gap <tape.csv> [max_events]   tape = the exchange trade log's lol / cs2 match-winner rows (esports-gap.yml)
One bet a match and rule: the first signal, up to 72 h before the start. Rule 2 = 2c+ and 15 min before, rule 3 = 3c+ and 2 h before. Since May 22 2026 a quote stamped k is the price at k + 60s."""
import bisect, datetime as dt, json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

FEE, SINCE, OUT = .0695, "2026-05-22", "backtest/esports_gap_bets.csv"
S = requests.Session(); S.mount("https://", HTTPAdapter(pool_maxsize=32))
norm = lambda x: re.sub(r"[^a-z0-9]", "", re.sub(r"\b(esports?|gaming|team|club|clan)\b", "", (x or "").lower()))
unix = lambda x: int(pd.Timestamp(x).timestamp())


def get(u, **p):
    for i in range(5):
        try:
            r = S.get(u, params=p, timeout=30)
            if r.status_code == 200: return r.json()
            if r.status_code in (400, 404): return {}
        except requests.RequestException: pass
        time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"gave up on {u} {p}")


def intl_events():
    out, days = {}, pd.date_range(SINCE, dt.date.today() + dt.timedelta(1))
    def day(a):
        tag, d = a
        r = []
        for off in range(0, 1000, 100):
            e = get("https://gamma-api.polymarket.com/events", tag_slug=tag, closed="true", limit=100, offset=off,
                    end_date_min=d.strftime("%Y-%m-%dT00:00:00Z"), end_date_max=(d + pd.Timedelta(days=1)).strftime("%Y-%m-%dT00:00:00Z")) or []
            r += e
            if len(e) < 100: break
        return r
    with ThreadPoolExecutor(8) as ex:
        for es in ex.map(day, [(t, d) for t in ("league-of-legends", "counter-strike-2") for d in days]):
            for e in es:
                m = next((m for m in e.get("markets") or [] if m.get("slug") == e["slug"]), None)
                if m and e["slug"].startswith(("lol-", "cs2-")) and float(m.get("volume") or 0) >= 20000 and m.get("gameStartTime"): out[e["slug"]] = m
    return out


def us_market(slug):
    for q in (slug, "aec-" + slug):
        ev = get("https://gateway.polymarket.us/v1/events", slug=q).get("events") or []
        m = next((m for e in ev for m in e.get("markets") or [] if m["slug"] == "aec-" + slug), None)
        if m: return slug, m.get("gameStartTime"), [(bool(s.get("long")), [s.get("description"), (s.get("team") or {}).get("name")]) for s in m["marketSides"]]
    return slug, None, []


def pair(ie, us):
    """international market + US market with the same two team names, starting within 3 h"""
    idx = {}
    for slug, start, sides in us:
        if start and len(sides) == 2:
            for a in sides[0][1]:
                for b in sides[1][1]:
                    if a and b: idx.setdefault(frozenset((norm(a), norm(b))), []).append((slug, unix(start), sides))
    out = []
    for slug, m in ie.items():
        o = json.loads(m["outcomes"]); gs = unix(m["gameStartTime"])
        c = {x[0]: x for x in idx.get(frozenset(map(norm, o)), []) if abs(x[1] - gs) <= 3 * 3600 and x[0][:3] == slug[:3]}
        if len(c) != 1 or norm(o[0]) == norm(o[1]): continue
        us_slug, us_gs, sides = next(iter(c.values()))
        is_long = {i: next(l for l, ns in sides if norm(o[i]) in map(norm, ns)) for i in (0, 1)}
        out.append((slug, us_slug, m, min(gs, us_gs), is_long))
    return out


def one(x):
    slug, us_slug, m, gs, is_long = x
    pay = [float(p) for p in json.loads(m["outcomePrices"])]
    if sorted(pay) != [0, 1]: return None, "not settled 0/1"
    toks, tr, a = json.loads(m["clobTokenIds"]), [], gs - 72 * 3600
    cur = {}
    for _ in range(60):   # newest first; the date filters are ignored by this API
        d = get("https://data-api.polymarket.com/v2/trades", condition=m["conditionId"], limit=500, **cur)
        rows = d.get("data") or []
        tr += rows
        cur = {"cursor": (d.get("pagination") or {}).get("next_cursor")}
        if not cur["cursor"] or not rows or rows[-1]["timestamp"] < a: break
    else: return None, "over 30,000 trades"
    tr = sorted((t["timestamp"], t["price"], toks.index(t["token_id"])) for t in tr if t["side"] == "BUY" and t["price"] * t["size"] >= 100
                and .15 <= t["price"] <= .85 and a <= t["timestamp"] <= gs - 900)
    if not tr: return None, "no $100+ buys"
    q = {}
    for s in range(tr[0][0] // 21600 * 21600, gs, 21600):
        for h in get("https://gateway.polymarket.us/v1/price-history", symbol="aec-" + us_slug, fidelity=1,
                     **{"timestamp.startTimestamp": s, "timestamp.endTimestamp": s + 21600}).get("history") or []: q[h["timestamp"] + 60] = h   # true time
    k = sorted(q)
    def ask(t, i, late=False):   # first quote at or after t (at most 5 min later); late=True: last quote at or before t
        j = bisect.bisect_right(k, t) - 1 if late else bisect.bisect_left(k, t)
        if not 0 <= j < len(k) or abs(k[j] - t) > (3600 if late else 300): return None
        v = q[k[j]].get("longPrice" if is_long[i] else "shortPrice")
        return float(v) if v is not None and .01 < float(v) < .99 else None
    out = []
    for rule, gap, before in ((2, .02, 900), (3, .03, 7200)):
        for t, p, i in tr:
            c = ask(t + 30, i) if t <= gs - before else None
            if c is None or not gap - 1e-9 <= p - c <= .05 + 1e-9: continue
            mine, other = ask(gs - 60, i, True), ask(gs - 60, 1 - i, True)
            close = None if None in (mine, other) or mine + other >= 1.06 else (mine + 1 - other) / 2
            out.append(dict(rule=rule, event=slug, us=us_slug, ts=t, start=gs, long=is_long[i], price=p, ask=c, opp=ask(t + 30, 1 - i), ask5=ask(t + 300, i), close=close, payout=pay[i]))
            break
    if out: return out, "bet"
    return None, "no gap"


def main(tape, cap=None):
    x = pd.read_csv(tape, names=["t", "slug", "p", "q"])
    x["slug"] = x.slug.str[4:]
    with ThreadPoolExecutor(16) as ex: us = list(ex.map(us_market, sorted(x.slug.unique())))
    ie = intl_events(); pairs = pair(ie, us)[:cap]
    print(len(us), "US markets,", len(ie), "international with $20k+,", len(pairs), "paired")
    with ThreadPoolExecutor(12) as ex: r = list(ex.map(one, pairs))
    print(pd.Series([w for _, w in r]).value_counts().to_dict())
    b = pd.DataFrame([d for a, _ in r for d in a or []])
    if b.empty: return
    x["s"] = pd.to_datetime(x.t, utc=True, format="ISO8601").astype("datetime64[ns, UTC]").astype("int64") / 1e9
    g = {s: d for s, d in x[x.slug.isin(b.us)].groupby("slug")}
    def sold(r, mins=10):   # contracts that traded at our ask in the next minutes. None traded doesn't mean none were for sale
        d = g.get(r.us); px = r.ask if r.long else 1 - r.ask
        d = d[(d.s >= r.ts + 5) & (d.s <= r.ts + mins * 60) & ((d.p - px).abs() < .0051)]
        return d.q.sum()
    b["q10"], b["q60"] = b.apply(sold, axis=1), b.apply(sold, axis=1, mins=60)
    b.to_csv(OUT, index=False)
    for rule, d in b.groupby("rule"):
        print("RULE", rule); report(d.copy())


def report(b):
    b["week"] = b.start // (7 * 86400)
    def line(name, d, col="ask"):
        d = d[d[col].notna() & d.close.notna()]
        if len(d) < 10: return print(name, len(d), "bets")
        c = d[col] + FEE * d[col] * (1 - d[col])
        w = pd.DataFrame(dict(w=d.week, n=1, f=d.close / c - 1, r=d.payout / c - 1)).groupby("w").sum().values
        s = w[np.random.default_rng(1).integers(0, len(w), (4000, len(w)))].sum(1)
        f, r = (np.percentile(s[:, j] / s[:, 0] * 100, [5, 95]).round(1) for j in (1, 2))
        print(f"{name}: {len(d)} bets, close {w[:, 1].sum() / len(d) * 100:+.1f}% {f}, ROI {w[:, 2].sum() / len(d) * 100:+.1f}% {r}")
    line("all", b); line("all, bought 5 min later", b, "ask5")
    line("LoL", b[b.event.str[:3] == "lol"]); line("CS2", b[b.event.str[:3] == "cs2"])
    line("30+ contracts traded at our ask within 10 min", b[b.q10 >= 30]); line("same within 60 min", b[b.q60 >= 30]); line("none in 60 min", b[b.q60 == 0])
    mo = pd.to_datetime(b.start, unit="s").dt.month
    for lo, hi in ((5, 8), (9, 9), (10, 12)): line(f"months {lo}-{hi}", b[mo.between(lo, hi)])
    line("since October, 5 min later", b[mo >= 10], "ask5")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else None)
