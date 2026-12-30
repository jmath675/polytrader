"""Raw pull of free CBB data into data/cbb/ (committed back to the research branch by the workflow).
- ESPN scoreboard: every D1 game per day with the listed spread/total/moneyline, 2019-2027 seasons -> espn_games_<season>.csv
- Open and close lines per game from ESPN (espn_odds)
Season = its end year (2027 = the 2026-27 season)."""
import csv, datetime as dt, gzip, os, sys, time, requests
from concurrent.futures import ThreadPoolExecutor
H = {"User-Agent": "Mozilla/5.0 (research script)"}
OUT = "data/cbb"; os.makedirs(OUT, exist_ok=True)
S = requests.Session(); S.headers.update(H)
def get(url, headers=None, params=None):
    for i in range(4):
        try:
            r = S.get(url, headers=headers, params=params, timeout=60)
            if r.ok: return r
            if r.status_code in (401, 403, 404, 405): print(r.status_code, url); return None
        except Exception as e:
            print("ERR", url, e)
        time.sleep(2 * (i + 1))
    return None
def save(path, content):
    with gzip.open(os.path.join(OUT, path + ".gz"), "wb") as f: f.write(content)
def espn_day(d):
    r = get("https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard",
            params={"dates": d.strftime("%Y%m%d"), "groups": 50, "limit": 500})
    rows = []
    if r is None: return rows
    for ev in r.json().get("events", []):
        c = ev["competitions"][0]; t = {x["homeAway"]: x for x in c["competitors"]}
        if "home" not in t or "away" not in t: continue
        o = (c.get("odds") or [{}])[0]
        rows.append({
            "date": ev["date"], "event_id": ev["id"], "neutral": c.get("neutralSite"),
            "status": c["status"]["type"]["name"],
            "home": t["home"]["team"].get("location"), "home_abbr": t["home"]["team"].get("abbreviation"), "home_id": t["home"]["team"]["id"],
            "away": t["away"]["team"].get("location"), "away_abbr": t["away"]["team"].get("abbreviation"), "away_id": t["away"]["team"]["id"],
            "home_score": t["home"].get("score"), "away_score": t["away"].get("score"),
            "provider": (o.get("provider") or {}).get("name"), "details": o.get("details"), "spread": o.get("spread"),
            "over_under": o.get("overUnder"),
            "home_ml": (o.get("homeTeamOdds") or {}).get("moneyLine"), "away_ml": (o.get("awayTeamOdds") or {}).get("moneyLine"),
            "home_fav": (o.get("homeTeamOdds") or {}).get("favorite"),
            "period": c["status"].get("period"), "home_name": t["home"]["team"].get("displayName"), "away_name": t["away"]["team"].get("displayName"),
        })
    return rows
def espn():
    for season in [int(x) for x in os.environ.get("ESPN_SEASONS", " ".join(map(str, range(2019, 2028)))).split()]:
        start, end = dt.date(season - 1, 11, 1), min(dt.date(season, 4, 10), dt.date.today())
        days = [start + dt.timedelta(n) for n in range((end - start).days + 1)]
        with ThreadPoolExecutor(6) as ex: rows = [r for day in ex.map(espn_day, days) for r in day]
        if not rows: continue
        p = os.path.join(OUT, f"espn_games_{season}.csv.gz")
        with gzip.open(p, "wt", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
        print("espn", season, len(rows), "games,", sum(1 for r in rows if r["spread"] is not None), "with a spread")
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/mens-college-basketball/events/{0}/competitions/{0}/odds"
def _strip(x):
    if isinstance(x, dict): return {k: _strip(v) for k, v in x.items() if k not in ("$ref", "links", "team")}
    if isinstance(x, list): return [_strip(v) for v in x]
    return x
def _odds(eid):
    r = get(CORE.format(eid))
    return {"event_id": eid, "items": _strip(r.json().get("items", [])) if r is not None else None}
def espn_odds():
    """Open/close spread, total and moneyline per game from ESPN's core API (one request per game)."""
    import json
    seasons = [int(x) for x in os.environ.get("ODDS_SEASONS", "2027 2026 2025 2024 2023 2022").split()]
    for season in seasons:
        with gzip.open(os.path.join(OUT, f"espn_games_{season}.csv.gz"), "rt") as f:
            ids = [r["event_id"] for r in csv.DictReader(f) if r["status"] == "STATUS_FINAL"]
        with ThreadPoolExecutor(8) as ex: res = list(ex.map(_odds, ids))
        with gzip.open(os.path.join(OUT, f"espn_odds_{season}.jsonl.gz"), "wt") as f:
            for r in res: f.write(json.dumps(r) + "\n")
        print("espn_odds", season, len(ids), "games,", sum(1 for r in res if r["items"]), "with odds", flush=True)
if __name__ == "__main__":
    for step in sys.argv[1:] or open("models/cbb/steps.txt").read().split():
        globals()[step]()
