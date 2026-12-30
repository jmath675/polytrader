"""NHL games and closing lines from ESPN -> data/nhl/games.csv.gz, lines.csv.gz, for the Team Trends tab. Adds only what is missing (trader-bets.yml).
Usage: python models/nhl/pull.py [games] [lines]"""
import datetime as dt, os, sys
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
sys.path[:0] = ["models/cbb"]
import lines as L, pull as C

D, FIRST = "data/nhl", 2024   # season = the year it ends. Before 2023-24 ESPN has no closing lines, only an odd leftover price
TODAY = dt.datetime.now(dt.timezone.utc).date()
SEASON = TODAY.year + (TODAY.month >= 9)
BOARD = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard"
C.CORE = "https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{0}/competitions/{0}/odds"
old = lambda p: pd.read_csv(p) if os.path.exists(p) else pd.DataFrame()


def row(e):
    c = e["competitions"][0]; t = {x["homeAway"]: x for x in c["competitors"]}
    return dict(game_id=int(e["id"]), season=e["season"]["year"], season_type=e["season"]["type"], tip=e["date"], neutral=bool(c.get("neutralSite")), status=c["status"]["type"]["name"],
                **{f"{s}{k}": f(t[s]) for s in ("home", "away") for k, f in (("_id", lambda x: int(x["team"]["id"])), ("", lambda x: x["team"]["abbreviation"]), ("_score", lambda x: int(x.get("score") or 0)))})


def games():
    G = old(f"{D}/games.csv.gz")
    a = TODAY - dt.timedelta(10) if len(G) else dt.date(FIRST - 1, 9, 1)   # the last 10 days again, for late finals
    if len(G): a = min(a, pd.Timestamp(G.tip.max()).date() - dt.timedelta(2))
    days = [d.date() for d in pd.date_range(a, TODAY) if d.month not in (7, 8)]
    def day(d):
        r = C.get(BOARD, params={"dates": f"{d:%Y%m%d}", "limit": 100})
        if r is None: raise RuntimeError(f"no scoreboard for {d}")   # a hole here would never be filled
        return [row(e) for e in r.json()["events"]]
    with ThreadPoolExecutor(8) as ex: new = pd.DataFrame([x for y in ex.map(day, days) for x in y])
    g = pd.concat([G, new]).drop_duplicates("game_id", keep="last")
    g = g[g.status.eq("STATUS_FINAL") & g.season_type.isin([2, 3])].sort_values(["tip", "game_id"])
    g.to_csv(f"{D}/games.csv.gz", index=False); print(len(g), "games, last", g.tip.max())


def lines():
    g, have = pd.read_csv(f"{D}/games.csv.gz"), old(f"{D}/lines.csv.gz")
    ids = g.game_id.tolist() if not len(have) else g.game_id[~g.game_id.isin(have.event_id) & (g.season == SEASON)].tolist()
    if not ids: return
    with ThreadPoolExecutor(8) as ex: raw = list(ex.map(C._odds, ids))
    d = L.table(r for r in raw if r["items"])
    pd.concat([have, d]).to_csv(f"{D}/lines.csv.gz", index=False); print(len(ids), "games,", len(d), "with lines")


if __name__ == "__main__":
    os.makedirs(D, exist_ok=True)
    for s in sys.argv[1:] or ["games", "lines"]: globals()[s]()
