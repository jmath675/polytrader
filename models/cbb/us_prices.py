"""Save Polymarket US prices for every finished 2026-27 college basketball game -> data/cbb/us_prices/<US date>.csv.gz.
One row per market (full-game and first-half spreads and totals, team totals, moneyline), same price columns as models/nfl/us_prices.py:
l_<h> / s_<h> = cents to buy the long / short side h hours before tip, won = payout of the long side. team1 is listed first in the slug.
Full-game lines open about a day before tip, team totals about 21 hours, first halves about 6.
Usage: python models/cbb/us_prices.py [max_days]   (cbb-us-prices workflow; days already saved are skipped)"""
import datetime as dt, os, re, sys
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
sys.path.insert(0, "models/nfl")   # before models/cbb, whose predict.py has the same name
import us_prices as N

OUT, START = "data/cbb/us_prices", dt.date(2026, 11, 1)
N.HOURS = [48, 36, 27, 24, 21, 18, 15, 12, 9, 6, 5, 4, 3, 2, 1, 0.5, 0]
N.S.mount("https://", N.requests.adapters.HTTPAdapter(pool_maxsize=24))


def slugs(day):
    """Games dated `day` on Polymarket US. The list only carries the main market, so each game is fetched again by slug."""
    out, off = set(), 0
    while True:
        page = N.get("events", limit=100, offset=off, tagSlug="cbb", endDateMin=f"{day}T00:00:00Z", endDateMax=f"{day + dt.timedelta(2)}T12:00:00Z").get("events") or []
        out |= {e["slug"] for e in page if re.fullmatch(rf"cbb-[a-z0-9]+-[a-z0-9]+-{day}", e["slug"])}
        off += 100
        if len(page) < 100:
            return sorted(out)


def row(a):
    e, m = a
    start = int(dt.datetime.fromisoformat(m["gameStartTime"].replace("Z", "+00:00")).timestamp())
    h = N.get("price-history", symbol=m["slug"], fidelity=5, **{"timestamp.startTimestamp": start - 49 * 3600, "timestamp.endTimestamp": start})
    t = [x["name"] for x in e["teams"]] + [None, None]
    return {"event": e["slug"], "tip": m["gameStartTime"], "team1": t[0], "team2": t[1], "slug": m["slug"], "type": m["sportsMarketType"].removeprefix("basketball_team_"),
            "title": m.get("title"), "line": m.get("line"), "won": pd.to_numeric(m["outcomePrices"].strip("[]").split(",")[0].strip('" ')),
            **N.at_hours(h.get("history") or [], start)}


def pull(day):
    with ThreadPoolExecutor(24) as ex:
        ev = [e[0] for e in ex.map(lambda s: N.get("events", slug=s).get("events"), slugs(day)) if e]
        ms = [(e, m) for e in ev for m in e.get("markets") or [] if m.get("gameStartTime") and "race_to" not in m["sportsMarketType"]]
        done = [x for x in ms if x[1].get("closed")]
        if len(done) < 0.9 * len(ms):
            print("not settled yet:", day, len(done), "of", len(ms)); return
        d = pd.DataFrame(list(ex.map(row, done)))
    if len(d):
        d = d.dropna(subset=["l_0", "s_0"], how="all")
        d.to_csv(f"{OUT}/{day}.csv.gz", index=False)
    print(day, len(ev), "games", len(d), "markets", flush=True)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    days = [START + dt.timedelta(n) for n in range((dt.datetime.now(dt.timezone.utc).date() - START).days)]
    for day in [d for d in days if not os.path.exists(f"{OUT}/{d}.csv.gz")][:int(sys.argv[1]) if len(sys.argv) > 1 else None]:
        pull(day)
