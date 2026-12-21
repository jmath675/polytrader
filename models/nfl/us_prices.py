"""Save Polymarket US prices for every market of each finished NFL game this season -> data/nfl/us_prices/<game_id>.csv.gz.
Polymarket US keeps the full price history, so nothing is lost between runs: each run adds the games not saved yet.
One row per market. won = payout of the first ("long") side. l_<h> and s_<h> = cents to buy the long / short side h hours before
kickoff (last displayed price at or before that time; blank = no price yet). Prices don't show how many shares were for sale.
Usage: python models/nfl/us_prices.py [max_games]   (runs daily in the nfl-us-prices workflow)"""
import bisect, datetime as dt, os, sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests
from predict import SCHEDULE

GW, OUT = "https://gateway.polymarket.us/v1", "data/nfl/us_prices"
HOURS = [168, 144, 120, 96, 72, 60, 48, 36, 24, 18, 12, 8, 6, 4, 3, 2.5, 2, 1.75, 1.5, 1.25, 1, 0.75, 0.5, 0.25, 0]
CODES = {"LA": ["la", "lar"], "JAX": ["jax", "jac"], "WAS": ["was", "wsh"], "LV": ["lv", "lvr"], "ARI": ["ari", "arz"]}
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))


def get(path, **params):
    for i in range(5):
        try:
            r = S.get(f"{GW}/{path}", params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.RequestException(r.status_code)
            return r.json() if r.ok else {}
        except (requests.RequestException, ValueError):
            time.sleep(2 ** i)
    raise RuntimeError(f"{path} {params}")


def event(g):
    for a in CODES.get(g.away_team, [g.away_team.lower()]):
        for h in CODES.get(g.home_team, [g.home_team.lower()]):
            e = get("events", slug=f"nfl-{a}-{h}-{g.gameday}").get("events") or []
            if e and e[0].get("markets"):
                return e[0]


def at_hours(history, start):
    """{column: cents} from [{timestamp, longPrice, shortPrice}] sorted by time."""
    ts, out = [p["timestamp"] for p in history], {}
    for h in HOURS:
        i = bisect.bisect_right(ts, start - h * 3600) - 1
        for side, key in (("l", "longPrice"), ("s", "shortPrice")):
            v = history[i].get(key) if i >= 0 else None
            out[f"{side}_{h:g}"] = None if v is None else round(100 * float(v), 1)
    return out


def pull(g):
    e = event(g)
    if not e:
        print("not on Polymarket US:", g.game_id)
        return
    ms = [m for m in e["markets"] if m.get("closed") and m.get("gameStartTime")]
    def row(m):
        start = int(dt.datetime.fromisoformat(m["gameStartTime"].replace("Z", "+00:00")).timestamp())
        d = get("price-history", symbol=m["slug"], fidelity=5, **{"timestamp.startTimestamp": start - 169 * 3600, "timestamp.endTimestamp": start})
        return {"slug": m["slug"], "type": m["sportsMarketType"].removeprefix("football_"), "title": m.get("title"), "line": m.get("line"),
                "won": pd.to_numeric(m["outcomePrices"].strip('[]').split(",")[0].strip('" ')), **at_hours(d.get("history") or [], start)}
    with ThreadPoolExecutor(12) as ex:
        d = pd.DataFrame(list(ex.map(row, ms)))
    if len(d) < 0.9 * len(e["markets"]):
        print("not settled yet:", g.game_id, len(d), "of", len(e["markets"]))
        return
    d.dropna(subset=["l_0", "s_0"], how="all").to_csv(f"{OUT}/{g.game_id}.csv.gz", index=False)


def main():
    os.makedirs(OUT, exist_ok=True)
    g = pd.read_csv(SCHEDULE)
    g = g[(g.season == g.season.max()) & g.result.notna()]
    todo = g[~g.game_id.isin({f[:-7] for f in os.listdir(OUT)})].head(int(sys.argv[1]) if len(sys.argv) > 1 else 999)
    for x in todo.itertuples():
        pull(x)
    print(len(todo), "games tried,", len(os.listdir(OUT)), "saved")


if __name__ == "__main__":
    main()
