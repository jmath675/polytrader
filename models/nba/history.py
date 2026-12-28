"""NBA box scores for the 1999-00 to 2013-14 seasons from ESPN -> data/nba/games_early.csv.gz + box_<season>.csv.gz (same columns
as pull.py), and 2022-23 closing lines from Action Network -> data/nba/lines_an_2023.csv.gz. Run once by the nba-history workflow."""
import datetime as dt, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests

D, B = "data/nba", "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"
AN = "https://api.actionnetwork.com/web/v2/scoreboard/nba?period=game&date=%s"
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


def an(day):
    out = []
    for g in get(AN % day).get("games", []):
        t = {x["id"]: x["abbr"] for x in g["teams"]}
        for book, m in (g.get("markets") or {}).items():
            e = m.get("event", {})
            for k in ("spread", "total"):
                out += [dict(day=day, tip=g["start_time"], home=t.get(g["home_team_id"]), away=t.get(g["away_team_id"]), book=book, type=k, side=o.get("side"),
                             line=o.get("value"), odds=o.get("odds")) for o in e.get(k, []) if not o.get("is_live")]
    return out


if __name__ == "__main__":
    G = []
    with ThreadPoolExecutor(12) as ex:
        for y in range(2000, 2015):
            ev = {e["id"]: e for d in ex.map(lambda d: get(B + f"scoreboard?limit=100&dates={d}"), days(f"{y-1}-10-20", f"{y}-06-30")) for e in d.get("events", [])}
            g = [game(e) for e in ev.values() if e["season"]["type"] in (2, 3)]
            b = [r for x in ex.map(box, [r["game_id"] for r in g if r["status"] == "STATUS_FINAL"]) for r in x]
            G += g; pd.DataFrame(b).to_csv(f"{D}/box_{y}.csv.gz", index=False)
            print(y, len(g), "games,", len({r["game_id"] for r in b}), "with box scores", flush=True)
        pd.DataFrame(G).to_csv(f"{D}/games_early.csv.gz", index=False)
        l = pd.DataFrame([r for x in ex.map(an, days("2022-10-18", "2023-06-13")) for r in x])
        l.to_csv(f"{D}/lines_an_2023.csv.gz", index=False); print("action network rows", len(l))
