"""Pull ESPN open/close NFL lines (spread, total, moneyline) for every game in nflverse games.csv with an ESPN id.
Writes data/nfl/espn_odds.jsonl.gz. Runs on GitHub runners (ESPN isn't reachable from the research container)."""
import gzip, json, os, time, requests, pandas as pd
from concurrent.futures import ThreadPoolExecutor
URL = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/events/{0}/competitions/{0}/odds"
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (research script)"
def strip(x):
    if isinstance(x, dict): return {k: strip(v) for k, v in x.items() if k not in ("$ref", "links", "team")}
    if isinstance(x, list): return [strip(v) for v in x]
    return x
def one(eid):
    for i in range(3):
        try:
            r = S.get(URL.format(eid), timeout=30)
            if r.ok: return {"espn": eid, "items": strip(r.json().get("items", []))}
            if r.status_code == 404: break
        except Exception: pass
        time.sleep(2 * (i + 1))
    return {"espn": eid, "items": None}
g = pd.read_csv("https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv")
ids = g[(g.season >= 2014) & g.espn.notna() & g.result.notna()].espn.astype(int).astype(str).tolist()
with ThreadPoolExecutor(8) as ex: res = list(ex.map(one, ids))
os.makedirs("data/nfl", exist_ok=True)
with gzip.open("data/nfl/espn_odds.jsonl.gz", "wt") as f:
    for r in res: f.write(json.dumps(r) + "\n")
print("nfl espn odds", len(ids), "games,", sum(1 for r in res if r["items"]), "with odds")
