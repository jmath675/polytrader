"""Check which CBB data hosts answer, and print a sample of each."""
import requests
H = {"User-Agent": "Mozilla/5.0 (research script)"}
URLS = [
    "https://barttorvik.com/2026_team_results.csv",
    "https://barttorvik.com/getgamestats.php?year=2025&csv=1",
    "https://barttorvik.com/2025_super_sked.csv",
    "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates=20250115&groups=50&limit=400",
    "https://api.collegebasketballdata.com/games?season=2025&team=Duke",
]
for u in URLS:
    try:
        r = requests.get(u, headers=H, timeout=30)
        print("==", u, r.status_code, len(r.content))
        print(r.content[:600].decode("utf-8", "replace"))
    except Exception as e:
        print("==", u, "ERR", e)
