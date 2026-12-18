"""Player box scores + pre-game injury lists for every final D1 game, from ESPN's game summary (one request per game).
Output per season: data/cbb/box_<season>.csv.gz (one row per player per game) and data/cbb/inj_<season>.csv.gz.
Resumable: games already in the file are skipped. Usage: python models/cbb/boxscores.py 2027 2026 ..."""
import csv, gzip, os, sys, time, requests
from concurrent.futures import ThreadPoolExecutor
D = "data/cbb"
U = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/summary"
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0 (research script)"
STATS = ["MIN", "PTS", "FG", "3PT", "FT", "REB", "AST", "TO", "STL", "BLK", "OREB", "DREB", "PF"]
BOX = ["event_id", "team_id", "athlete_id", "name", "pos", "starter", "dnp"] + STATS
INJ = ["event_id", "team_id", "athlete_id", "name", "status"]

def fetch(eid):
    for i in range(4):
        try:
            r = S.get(U, params={"event": eid}, timeout=30)
            if r.ok: return r.json()
            if r.status_code in (400, 404): return {}
        except Exception: pass
        time.sleep(2 * (i + 1))
    return None

def parse(eid, j):
    box, inj = [], []
    for t in (j.get("boxscore") or {}).get("players") or []:
        tid = (t.get("team") or {}).get("id")
        for st in t.get("statistics") or []:
            lab = st.get("labels") or []
            for a in st.get("athletes") or []:
                ath = a.get("athlete") or {}
                row = {"event_id": eid, "team_id": tid, "athlete_id": ath.get("id"), "name": ath.get("displayName"),
                       "pos": (ath.get("position") or {}).get("abbreviation"), "starter": a.get("starter"), "dnp": a.get("didNotPlay")}
                row.update({k: v for k, v in zip(lab, a.get("stats") or []) if k in STATS})
                box.append(row)
    for t in j.get("injuries") or []:
        tid = (t.get("team") or {}).get("id")
        for x in t.get("injuries") or []:
            ath = x.get("athlete") or {}
            inj.append({"event_id": eid, "team_id": tid, "athlete_id": ath.get("id"), "name": ath.get("displayName"), "status": x.get("status")})
    return box, inj

def season(s):
    with gzip.open(f"{D}/espn_games_{s}.csv.gz", "rt") as f:
        ids = [r["event_id"] for r in csv.DictReader(f) if r["status"] == "STATUS_FINAL"]
    bp, ip = f"{D}/box_{s}.csv.gz", f"{D}/inj_{s}.csv.gz"
    done = set()
    if os.path.exists(bp):
        with gzip.open(bp, "rt") as f: done = {r["event_id"] for r in csv.DictReader(f)}
    todo = [e for e in ids if e not in done]
    print(s, len(ids), "final games,", len(todo), "to pull", flush=True)
    new = os.path.exists(bp)
    with gzip.open(bp, "at", newline="") as fb, gzip.open(ip, "at", newline="") as fi:
        wb, wi = csv.DictWriter(fb, BOX), csv.DictWriter(fi, INJ)
        if not new: wb.writeheader(); wi.writeheader()
        with ThreadPoolExecutor(8) as ex:
            for n, (eid, j) in enumerate(zip(todo, ex.map(fetch, todo))):
                if not j: continue
                b, i = parse(eid, j); wb.writerows(b); wi.writerows(i)
                if n % 1000 == 0: print(" ", s, n, flush=True)

if __name__ == "__main__":
    for s in [int(x) for x in sys.argv[1:]] or [2027, 2026, 2025, 2024, 2023]:
        season(s)
