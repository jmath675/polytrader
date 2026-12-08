"""Raw pull of free CBB data into models/cbb/out/ (uploaded as a workflow artifact).
Torvik season files (ratings, schedule with predictions, game stats) for 2015-2026,
and CBBD games + betting lines when CBBD_API_KEY is set."""
import os, time, requests
H = {"User-Agent": "Mozilla/5.0 (research script)"}
OUT = "models/cbb/out"; os.makedirs(OUT, exist_ok=True)
def get(url, path, headers=None, params=None):
    for i in range(3):
        try:
            r = requests.get(url, headers={**H, **(headers or {})}, params=params, timeout=60)
            print(r.status_code, len(r.content), url, params or "")
            if r.ok and len(r.content) > 100:
                open(os.path.join(OUT, path), "wb").write(r.content); return True
            if r.status_code in (401, 403, 404): return False
        except Exception as e:
            print("ERR", url, e)
        time.sleep(2 * (i + 1))
    return False
for y in range(2015, 2027):
    get(f"https://barttorvik.com/{y}_team_results.csv", f"torvik_team_results_{y}.csv")
    get(f"https://barttorvik.com/{y}_super_sked.csv", f"torvik_super_sked_{y}.csv")
    get(f"https://barttorvik.com/getgamestats.php?year={y}&csv=1", f"torvik_gamestats_{y}.csv")
key = os.environ.get("CBBD_API_KEY")
if key:
    A = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    for y in range(2015, 2027):
        get("https://api.collegebasketballdata.com/lines", f"cbbd_lines_{y}.json", A, {"season": y})
        get("https://api.collegebasketballdata.com/games", f"cbbd_games_{y}.json", A, {"season": y})
else:
    print("CBBD_API_KEY not set: skipping closing lines")
