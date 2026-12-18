"""Polymarket college basketball game markets for one season, matched to ESPN games, plus pre-game price history.
- data/cbb/pm_markets_<season>.csv: per game, the moneyline and the most-traded spread rung (token for the named team).
- data/cbb/pm_prices_<season>.csv.gz: price history of those tokens, last 48h before tip.
Usage: python models/cbb/pm_cbb.py [season]   (season = end year, default 2027)"""
import csv, gzip, json, re, sys, time, requests, pandas as pd
from concurrent.futures import ThreadPoolExecutor
SEASON = int(sys.argv[1]) if len(sys.argv) > 1 else 2027
D = "data/cbb"; S = requests.Session(); S.headers["Accept-Encoding"] = "gzip"

def get(url, params):
    for i in range(6):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code == 429 or r.status_code >= 500: time.sleep(2 ** i); continue
            r.raise_for_status(); return r.json()
        except Exception as e:
            print("retry", url, e, flush=True); time.sleep(2 ** i)
    return None

def events():
    P = {"tag_slug": "ncaa-basketball", "limit": 50, "start_date_min": f"{SEASON - 1}-09-01T00:00:00Z"}
    out = {}
    for closed in ("true", "false"):
        cur = None
        while True:
            j = get("https://gamma-api.polymarket.com/events/keyset", {**P, "closed": closed, **({"after_cursor": cur} if cur else {})})
            if not j or not j.get("events"): break
            for e in j["events"]:
                if re.match(r"cbb-[a-z0-9]+-[a-z0-9]+-\d{4}-\d\d-\d\d$", e["slug"]): out[e["slug"]] = e
            cur = j.get("next_cursor")
            if not cur: break
    print("events", len(out), flush=True)
    return out

def markets(ev):
    rows = []
    for slug, e in ev.items():
        best = None
        for m in e.get("markets") or []:
            t = m.get("sportsMarketType"); q = m["question"]
            if t not in ("moneyline", "spreads") or any(k in q for k in ("1H", "2H", "Half")): continue
            out = json.loads(m["outcomes"]); tok = json.loads(m["clobTokenIds"])
            r = dict(slug=slug, title=e["title"], tip=m.get("gameStartTime"), kind=t, market_id=m["id"], question=q,
                     team=out[0], other=out[1], token=tok[0], volume=float(m.get("volumeNum") or 0), line=0.0,
                     final=json.loads(m.get("outcomePrices") or "[null]")[0])
            if t == "spreads":
                mm = re.match(r"Spread: (.+) \(([-+]?[\d.]+)\)", q)
                if not mm: continue
                r["team"], r["line"] = mm[1], float(mm[2])
                r["other"] = out[1] if out[0] == mm[1] else out[0]; r["token"] = tok[out.index(mm[1])] if mm[1] in out else None
                if r["token"] and (best is None or r["volume"] > best["volume"]): best = r
            else:
                rows.append(r)
        if best: rows.append(best)
    return pd.DataFrame(rows)

def match(m):
    """Attach the ESPN event: both teams' ESPN display names must match the Polymarket names, tip within 1 day."""
    g = pd.read_csv(f"{D}/espn_games_{SEASON}.csv.gz", dtype={"event_id": str})
    g["t"] = pd.to_datetime(g.date, utc=True); m["t"] = pd.to_datetime(m.tip, utc=True)
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    key = {}
    for r in g.itertuples():
        key.setdefault(frozenset((norm(r.home_name), norm(r.away_name))), []).append((r.t, r.event_id, norm(r.home_name)))
    ev, home = [], []
    for r in m.itertuples():
        c = [x for x in key.get(frozenset((norm(r.team), norm(r.other))), []) if pd.notna(r.t) and abs(x[0] - r.t) <= pd.Timedelta(days=1)]
        ev.append(c[0][1] if c else None); home.append(c[0][2] == norm(r.team) if c else None)
    m["event_id"], m["team_is_home"] = ev, home
    print("matched", m.event_id.notna().mean().round(3), "of", len(m), flush=True)
    return m.drop(columns="t")

def history(r):
    k = int(pd.Timestamp(r.tip).timestamp())
    j = get("https://data-api.polymarket.com/v2/prices-history", {"tokenId": r.token, "start": k - 2 * 86400, "end": k})
    return [] if not j else [(r.token, x["timestamp"], x["price"]) for x in j.get("data", [])]

if __name__ == "__main__":
    m = match(markets(events()))
    m.to_csv(f"{D}/pm_markets_{SEASON}.csv", index=False)
    done = m[m.tip.notna() & (pd.to_datetime(m.tip, utc=True) < pd.Timestamp.now(tz="UTC"))]
    with ThreadPoolExecutor(5) as ex, gzip.open(f"{D}/pm_prices_{SEASON}.csv.gz", "wt", newline="") as f:
        w = csv.writer(f); w.writerow(["token", "t", "p"])
        for n, rows in enumerate(ex.map(history, done.itertuples())):
            w.writerows(rows)
            if n % 1000 == 0: print("prices", n, len(done), flush=True)
