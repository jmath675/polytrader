"""CBB player props: Action Network's saved lines (free, no key, from Nov 2024), and a model that prices them.
pull(): every player's line and odds at each book, one call per day and stat -> data/cbb/hist_props.csv.gz
project(): expected minutes x per-minute rate for every player before every game, with our own projected score and who he plays"""
import sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, requests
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


BASE = ["points", "rebounds", "assists", "threes"]
def logs(season):
    """One row per player and game he played in, oldest first."""
    b = pd.read_csv(f"data/cbb/box_{season}.csv.gz").drop_duplicates(["event_id", "athlete_id"])
    g = v4.load(season).drop_duplicates("event_id").set_index("event_id")
    b = b[b.event_id.isin(g.index)]; num = lambda c: pd.to_numeric(b[c], errors="coerce").fillna(0)
    d = pd.DataFrame({"event_id": b.event_id, "team_id": b.team_id, "athlete_id": b.athlete_id, "name": b.name, "starter": b.starter.astype(str).eq("True") * 1.0, "min": num("MIN"),
                      "points": num("PTS"), "rebounds": num("REB"), "assists": num("AST"), "threes": pd.to_numeric(b["3PT"].astype(str).str.split("-").str[0], errors="coerce").fillna(0)})
    d = d[d["min"] > 0]; e = d.event_id
    d["day"], d["home"] = e.map(g.day).dt.tz_localize(None), d.team_id.eq(e.map(g.home_id)) * 1.0
    d["opp_id"] = e.map(g.away_id).where(d.home == 1, e.map(g.home_id))
    return d.sort_values(["day", "event_id"], kind="stable").reset_index(drop=True)


def before(d, key, cols, half_life):
    """Average of each key's earlier rows, newer ones counting more, and how many rows' worth of weight that is."""
    g = d.groupby(key, sort=False); f = .5 ** (1 / half_life)
    m = g[cols].transform(lambda x: x.shift().ewm(halflife=half_life).mean()); n = g.cumcount()
    return m.fillna(0), (1 - f ** n) / (1 - f)


def project(d, last, lines):
    """d = logs(), last = last season's rows of hist_player_seasons, lines = event_id -> (margin, total) from v4. Adds the columns FEATS uses."""
    d = d.copy(); last = last.groupby("athlete_id")[["games", "minutes", "points", "oreb", "dreb", "ast", "fg3m"]].sum()
    last["rebounds"], last["assists"], last["threes"] = last.oreb + last.dreb, last.ast, last.fg3m
    old = last.reindex(d.athlete_id).fillna(0).reset_index(drop=True)
    fast, n1 = before(d, "athlete_id", ["min", "starter"], 4); slow, n2 = before(d, "athlete_id", ["min"] + BASE, 15)
    mpg = (old.minutes / old.games.clip(lower=1)).where(old.games > 5, 18.0)
    d["n"] = d.groupby("athlete_id").cumcount(); d["xmin"] = (fast["min"] * n1 + mpg * 1.0) / (n1 + 1.0); d["xstart"] = fast.starter
    margin, total = d.event_id.map(lines.margin), d.event_id.map(lines.total)
    d["team_pts"] = (total + margin.where(d.home == 1, -margin)) / 2; d["blowout"] = (margin.abs() - 8).clip(lower=0)
    t = d.groupby(["event_id", "team_id", "opp_id", "day"], sort=False)[BASE].sum().reset_index()
    own, k1 = before(t, "team_id", BASE, 15); allow, k2 = before(t, "opp_id", BASE, 15); lg = t[BASE].mean()
    for c in BASE:
        w_old = (old.minutes * .5).clip(upper=250)
        d["r_" + c] = (slow[c] * n2 + old[c] / old.minutes.clip(lower=1) * w_old + lg[c] / 200 * 60) / (slow["min"] * n2 + w_old + 60)
        d["x_" + c] = d.xmin * d["r_" + c]
        t["opp_" + c] = np.log(((allow[c] * k2 + lg[c] * 6) / (k2 + 6)) / lg[c]); t["own_" + c] = (own[c] * k1 + lg[c] * 3) / (k1 + 3)
    d = d.merge(t[["event_id", "team_id"] + [p + c for p in ("opp_", "own_") for c in BASE]], on=["event_id", "team_id"], how="left")
    d["env"] = np.log(d.team_pts / d.own_points)
    return d
