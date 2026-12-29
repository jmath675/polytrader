"""Polymarket college basketball game markets for one season, matched to ESPN games, plus pre-game price history.
- data/cbb/pm_markets_<season>.csv: per game, the moneyline and the most-traded spread rung (token for the named team).
- data/cbb/pm_prices_<season>.csv.gz: price history of those tokens, last 48h before tip.
Usage: python models/cbb/pm_cbb.py [season]   (season = end year, default 2027)"""
import csv, gzip, json, os, re, sys, time, requests, pandas as pd
from concurrent.futures import ThreadPoolExecutor
SEASON = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 2027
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

def match(m, g=None):
    """Attach the ESPN event: exact display-name match first, else the same-day ESPN game whose two names share the
    most words with the Polymarket names (each side must share at least one word that isn't the mascot alone)."""
    g = pd.read_csv(f"{D}/espn_games_{SEASON}.csv.gz", dtype={"event_id": str}) if g is None else g.copy()
    g["t"] = pd.to_datetime(g.date, utc=True); m["t"] = pd.to_datetime(m.tip, utc=True)
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    words = lambda s: set(re.sub(r"[^a-z0-9 ]", " ", str(s).lower().replace("state", "st")).split())
    key = {}
    for r in g.itertuples():
        key.setdefault(frozenset((norm(r.home_name), norm(r.away_name))), []).append((r.t, r.event_id, norm(r.home_name)))
    def sim(a, b):
        wa, wb = words(a), words(b)
        return len(wa & wb) / len(wa | wb) if wa and wb else 0
    ev, home = [], []
    for r in m.itertuples():
        near = lambda t: pd.notna(r.t) and abs(t - r.t) <= pd.Timedelta(days=1)
        c = [x for x in key.get(frozenset((norm(r.team), norm(r.other))), []) if near(x[0])]
        if c:
            ev.append(c[0][1]); home.append(c[0][2] == norm(r.team)); continue
        best, bs = None, 0.0
        for x in g[g.t.between(r.t - pd.Timedelta(days=1), r.t + pd.Timedelta(days=1))].itertuples() if pd.notna(r.t) else []:
            for h_is_team in (True, False):
                a, b = (x.home_name, x.away_name) if h_is_team else (x.away_name, x.home_name)
                s1, s2 = sim(r.team, a), sim(r.other, b)
                if min(s1, s2) >= 0.34 and s1 + s2 > bs: best, bs = (x.event_id, h_is_team), s1 + s2
        ev.append(best[0] if best else None); home.append(best[1] if best else None)
    m["event_id"], m["team_is_home"] = ev, home
    print("matched", round(m.event_id.notna().mean(), 3), "of", len(m), flush=True)
    return m.drop(columns="t")

def history(r):
    k = int(pd.Timestamp(r.tip).timestamp())
    j = get("https://data-api.polymarket.com/v2/prices-history", {"tokenId": r.token, "start": k - 2 * 86400, "end": k})
    return [] if not j else [(r.token, x["timestamp"], x["price"]) for x in j.get("data", [])]

def saved(path, before, done, days=2):
    """{token: price rows} from the last run, for games that tipped off 2+ days ago at the same tip time: those can't change."""
    if not before: return {}
    ok = {r.token for r in done.itertuples() if str(r.tip) == before.get(r.token) and pd.Timestamp(r.tip) < pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)}
    out = {}
    with gzip.open(path, "rt", newline="") as f:
        for r in csv.DictReader(f):
            if r["token"] in ok: out.setdefault(r["token"], []).append((r["token"], r["t"], r["p"]))
    return out

if __name__ == "__main__":
    if "--rematch" in sys.argv:  # re-run matching on saved markets only
        m = match(pd.read_csv(f"{D}/pm_markets_{SEASON}.csv", dtype={"token": str})); m.to_csv(f"{D}/pm_markets_{SEASON}.csv", index=False); sys.exit()
    M, P = f"{D}/pm_markets_{SEASON}.csv", f"{D}/pm_prices_{SEASON}.csv.gz"
    before = pd.read_csv(M, dtype=str).set_index("token").tip.to_dict() if os.path.exists(M) and os.path.exists(P) else {}
    m = match(markets(events()))
    m.to_csv(M, index=False)
    done = m[m.tip.notna() & (pd.to_datetime(m.tip, utc=True) < pd.Timestamp.now(tz="UTC"))]
    old = saved(P, before, done)
    print(len(old), "games' prices already saved", flush=True)
    with ThreadPoolExecutor(5) as ex, gzip.open(P + ".tmp", "wt", newline="") as f:
        w = csv.writer(f); w.writerow(["token", "t", "p"])
        for n, rows in enumerate(ex.map(lambda r: old.get(r.token) or history(r), done.itertuples())):
            w.writerows(rows)
            if n % 1000 == 0: print("prices", n, len(done), flush=True)
    os.replace(P + ".tmp", P)   # only a complete file replaces the old one
