"""NBA box scores for the 1999-00 to 2013-14 seasons from ESPN -> data/nba/games_early.csv.gz + box_<season>.csv.gz (same columns
as pull.py), and 2022-23 closing lines (ESPN consensus) -> data/nba/lines_espn_2023.csv.gz,
and sportsbook player props since 2023-24 (Action Network) -> data/nba/book_props_<season>.csv.gz. Run once by the nba-history workflow."""
import os, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests

D, B = "data/nba", "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
AN = "https://api.actionnetwork.com/web/v2/scoreboard/nba/markets?bookIds=15,30,49,68,69,71,75,79&customPickTypes=%s&date=%s"
KIND = {"pts": "core_bet_type_27_points", "reb": "core_bet_type_23_rebounds", "ast": "core_bet_type_26_assists", "fg3": "core_bet_type_21_3fgm"}
NUM = {"minutes": "minutes", "points": "points", "offensiveRebounds": "offensive_rebounds", "defensiveRebounds": "defensive_rebounds",
       "assists": "assists", "steals": "steals", "blocks": "blocks", "turnovers": "turnovers", "fouls": "fouls", "plusMinus": "plus_minus"}
PAIR = {"fieldGoals": "field_goals", "threePointFieldGoals": "three_point_field_goals", "freeThrows": "free_throws"}


def get(url):
    for i in range(5):
        try:
            r = requests.get(url, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
            if r.ok: return r.json()
        except (requests.RequestException, ValueError): pass
        time.sleep(1.5 * (i + 1))
    return {}


def days(a, b): return [f"{d:%Y%m%d}" for d in pd.date_range(a, b)]


def game(e):
    c = e["competitions"][0]; s = {t["homeAway"]: t for t in c["competitors"]}; h, a = s["home"], s["away"]
    return dict(game_id=e["id"], season=e["season"]["year"], season_type=e["season"]["type"], tip=e["date"], neutral=c.get("neutralSite"), home_id=h["team"]["id"],
                away_id=a["team"]["id"], home=h["team"].get("abbreviation"), away=a["team"].get("abbreviation"), home_score=h.get("score"), away_score=a.get("score"),
                status=e["status"]["type"]["name"])


def box(i):
    out = []
    for t in get(B + f"summary?event={i}").get("boxscore", {}).get("players", []):
        st = t["statistics"][0]
        for p in st["athletes"]:
            a = p["athlete"]; v = dict(zip(st["keys"], p.get("stats") or []))
            r = dict(game_id=i, team_id=t["team"]["id"], athlete_id=a.get("id"), athlete_display_name=a.get("displayName"), starter=p.get("starter"),
                     athlete_position_abbreviation=a.get("position", {}).get("abbreviation"), did_not_play=p.get("didNotPlay"), reason=p.get("reason"))
            r |= {n: v.get(k) for k, n in NUM.items()}
            for k, n in PAIR.items():
                m = str(v.get(f"{k}Made-{k}Attempted", "-")).split("-"); r[n + "_made"], r[n + "_attempted"] = m[0], m[-1]
            out.append(r)
    return out


def lines(i):
    """Closing spread (home side) and total: ESPN's consensus."""
    for p in get(B + f"summary?event={i}").get("pickcenter", []):
        if p["provider"]["name"] == "consensus":
            return dict(game_id=i, close_spread=p.get("spread"), close_total=p.get("overUnder"), details=p.get("details"))



def props(job):
    """Every sportsbook's last pre-game player prop lines on one US date. Book 15 = average of books, 30 = opening lines."""
    day, (stat, kind) = job; r = get(AN % (kind, day)); who = {p["id"]: p["full_name"] for p in r.get("players") or []}; tip, out = {g["id"]: g["start_time"] for g in r.get("games") or []}, {}
    def walk(o):
        if isinstance(o, dict) and o.get("player_id") and "odds" in o:
            if o.get("type") == kind and not o.get("is_live") and o.get("side") in ("over", "under"):
                k = (day, stat, o["event_id"], o["player_id"], o["book_id"], o["value"]); out.setdefault(k, {})[o["side"]] = o["odds"]
        elif isinstance(o, (dict, list)):
            for v in (o.values() if isinstance(o, dict) else o): walk(v)
    walk(r)
    return [dict(date=k[0], stat=k[1], tip=tip.get(k[2]), player=who.get(k[3]), book=k[4], line=k[5], over=v.get("over"), under=v.get("under")) for k, v in out.items()]


if __name__ == "__main__":
    with ThreadPoolExecutor(12) as ex:
        for y in range(2000, 2015):
            if os.path.exists(f"{D}/box_{y}.csv.gz"): continue
            ev = {e["id"]: e for d in ex.map(lambda d: get(B + f"scoreboard?limit=100&dates={d}"), days(f"{y-1}-10-20", f"{y}-06-30")) for e in d.get("events", [])}
            g = [game(e) for e in ev.values() if e["season"]["type"] in (2, 3)]
            b = [r for x in ex.map(box, [r["game_id"] for r in g if r["status"] == "STATUS_FINAL"]) for r in x]
            pd.DataFrame(b).to_csv(f"{D}/box_{y}.csv.gz", index=False)
            path = f"{D}/games_early.csv.gz"
            pd.concat([pd.read_csv(path) if os.path.exists(path) else pd.DataFrame(), pd.DataFrame(g)]).to_csv(path, index=False)
            print(y, len(g), "games,", len({r["game_id"] for r in b}), "with box scores", flush=True)
        G = pd.read_csv(f"{D}/games.csv.gz"); G = G[G.status == "STATUS_FINAL"]
        if not os.path.exists(f"{D}/lines_espn_2023.csv.gz"):
            pd.DataFrame([r for r in ex.map(lines, G[G.season == 2023].game_id) if r]).to_csv(f"{D}/lines_espn_2023.csv.gz", index=False)
        G["day"] = pd.to_datetime(G.tip, utc=True, format="mixed").dt.tz_convert("America/New_York").dt.strftime("%Y%m%d")
    with ThreadPoolExecutor(6) as ex:
        for y in range(2024, 2028):
            path = f"{D}/book_props_{y}.csv.gz"
            if os.path.exists(path): continue
            p = pd.DataFrame([r for x in ex.map(props, [(d, k) for d in sorted(set(G.day[G.season == y])) for k in KIND.items()]) for r in x])
            p.to_csv(path, index=False); print(y, len(p), "prop lines,", p.date.nunique(), "days", flush=True)
