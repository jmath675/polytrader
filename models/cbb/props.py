"""CBB player props: Action Network's saved lines (free, no key, from Nov 2024), and a model that prices them.
pull(): every player's line and odds at each book, one call per day and stat -> data/cbb/hist_props.csv.gz"""
import sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests
sys.path.insert(0, "models/cbb")
import v4
STATS = {"points": "27_points", "rebounds": "23_rebounds", "assists": "26_assists", "threes": "21_3fgm", "pra": "85_points_rebounds_assists"}
BOOKS = {15: "consensus", 30: "open", 68: "dk", 69: "fanduel", 71: "rivers", 75: "mgm", 79: "bet365"}
FILE = "data/cbb/hist_props.csv.gz"


def day_lines(day, stat):
    """One row per player and book: line, odds on the over and under. day = US date of the games."""
    url = "https://api.actionnetwork.com/web/v2/scoreboard/ncaab/markets"
    for i in range(4):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=40, params={"bookIds": ",".join(map(str, BOOKS)), "date": f"{day:%Y%m%d}", "customPickTypes": "core_bet_type_" + STATS[stat]})
            if r.ok: break
        except requests.RequestException: pass
        time.sleep(3 * (i + 1))
    else: raise RuntimeError(f"no answer for {day:%Y-%m-%d} {stat}")
    time.sleep(.3); j = r.json()
    games = {g["id"]: g for g in j.get("games") or []}; names = {p["id"]: p["full_name"] for p in j.get("players") or []}
    rows = [(x["event_id"], x["player_id"], BOOKS.get(x["book_id"]), x["value"], x["side"], x["odds"]) for b in (j.get("markets") or {}).values() if isinstance(b, dict)
            for v in (b.get("event") or {}).values() for x in v if not x.get("is_live") and x.get("player_id")]
    if not rows: return None
    d = pd.DataFrame(rows, columns=["game", "player_id", "book", "line", "side", "odds"]).drop_duplicates(["game", "player_id", "book", "line", "side"])
    d = d.pivot(index=["game", "player_id", "book", "line"], columns="side", values="odds").reindex(columns=["over", "under"]).reset_index()
    d["player"], d["day"], d["stat"] = d.player_id.map(names), f"{day:%Y-%m-%d}", stat
    for s in v4.SIDES: d[s] = [games[k][s + "_team"]["full_name"] if k in games else None for k in d.game]
    return d


def pull(seasons=(2025, 2026, 2027)):
    days = [x for s in seasons for x in sorted(v4.load(s).day.dt.tz_localize(None).unique())]
    with ThreadPoolExecutor(3) as ex: got = [x for x in ex.map(lambda j: day_lines(*j), [(d, s) for d in days for s in STATS]) if x is not None]
    d = pd.concat(got); d["season"] = pd.to_datetime(d.day).map(lambda t: t.year + (t.month > 7))
    d.to_csv(FILE, index=False); print(len(d), d.groupby(["season", "stat"]).player_id.size().to_dict())
