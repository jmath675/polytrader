"""NBA data -> data/nba/. Each step only adds what is missing. Usage: python models/nba/pull.py <step>   (nba-data workflow)
games     games.csv.gz + box_<season>.csv.gz: every game and player box score since 2014-15 (season = the year it ends)
lines     lines_<season>.csv.gz: opening and closing spread and total from ESPN
injuries  injury_changes.csv.gz: each time a player's status changed on the league's official report (published every 15 minutes), this season
prices    us_prices/<date>.csv.gz: Polymarket US prices of each finished game, same columns as data/cbb/us_prices. paths.csv.gz: 5-minute prices of
          each game's main spread, total and moneyline over the last 12 hours
books     books.csv: real order books in the last 7 hours before tip-off: what $15 and $50 really cost"""
import datetime as dt, gzip, io, json, os, random, re, sys, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests
sys.path[:0] = ["models/nfl", "models/cbb"]
import us_prices as N
from real_books import best, cents, fill

D, NOW = "data/nba", dt.datetime.now(dt.timezone.utc)
SEASON = NOW.year + (NOW.month >= 9)
SD = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_nba_%s/%s_%d.csv"
CORE = "https://sports.core.api.espn.com/v2/sports/basketball/leagues/nba/events/{0}/competitions/{0}/odds"
PDF = "https://ak-static.cms.nba.com/referee/injury/Injury-Report_%s.pdf"
GAME = {"game_id": "game_id", "season": "season", "season_type": "season_type", "date": "tip", "neutral_site": "neutral", "home_id": "home_id", "away_id": "away_id",
        "home_abbreviation": "home", "away_abbreviation": "away", "home_score": "home_score", "away_score": "away_score", "status_type_name": "status"}
BOX = ["game_id", "team_id", "athlete_id", "athlete_display_name", "athlete_position_abbreviation", "starter", "did_not_play", "reason", "minutes", "points", "field_goals_made",
       "field_goals_attempted", "three_point_field_goals_made", "three_point_field_goals_attempted", "free_throws_made", "free_throws_attempted", "offensive_rebounds",
       "defensive_rebounds", "assists", "steals", "blocks", "turnovers", "fouls", "plus_minus"]


def old(path, **kw):
    return pd.read_csv(path, **kw) if os.path.exists(path) else pd.DataFrame()


def games():
    G = old(f"{D}/games.csv.gz")
    read = lambda kind, name, y: pd.read_csv(io.BytesIO(requests.get(SD % (kind, name, y), timeout=120).content), low_memory=False)
    new = []
    for y in range(SEASON if len(G) else 2015, SEASON + 1):
        new.append(read("schedules", "nba_schedule", y)[list(GAME)].rename(columns=GAME))
        read("player_boxscores", "player_box", y).reindex(columns=BOX).drop_duplicates(["game_id", "athlete_id"]).to_csv(f"{D}/box_{y}.csv.gz", index=False)
    g = pd.concat(new)
    if len(G): g = pd.concat([G[~G.season.isin(g.season)], g])
    g = g.drop_duplicates("game_id").sort_values(["tip", "game_id"])
    g.to_csv(f"{D}/games.csv.gz", index=False)
    print(len(g), "games, last", g[g.status == "STATUS_FINAL"].tip.max())


def lines():
    import lines as L, pull as C   # models/cbb
    C.CORE = CORE
    g = pd.read_csv(f"{D}/games.csv.gz"); g = g[g.status == "STATUS_FINAL"]
    for y in range(2019, SEASON + 1):
        path = f"{D}/lines_{y}.csv.gz"; have = old(path)
        ids = [i for i in g[g.season == y].game_id if not len(have) or i not in set(have.event_id)]
        if len(have) and y < SEASON or not ids: continue
        with ThreadPoolExecutor(8) as ex: raw = list(ex.map(C._odds, ids))
        d = L.table(r for r in raw if r["items"])
        pd.concat([have, d]).to_csv(path, index=False)
        print(y, len(ids), "games,", len(d), "with lines")


STATUS = re.compile(r"([^\W\d_][\w.'’-]*(?:\s?(?:Jr\.|Sr\.|III|II|IV))?,\s?[^\W\d_][\w.'’-]*(?:\s[^\W\d_][\w.'’-]*)?)\s+(Out|Questionable|Doubtful|Probable|Available)\b")


def report(t):
    """(time, {player: status}) of the official report published at US Eastern time t, or None."""
    from pypdf import PdfReader
    for f in ("%Y-%m-%d_%I_%M%p", "%Y-%m-%d_%I%p") if t.minute == 0 else ("%Y-%m-%d_%I_%M%p",):
        for i in range(3):
            try:
                r = requests.get(PDF % t.strftime(f), timeout=30, headers={"User-Agent": "Mozilla/5.0"}); break
            except requests.RequestException: time.sleep(2)
        else: continue
        if r.ok and r.content[:4] == b"%PDF":
            text = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(r.content)).pages)
            return t, {re.sub(r",\s*", ", ", re.sub(r"\s+", " ", n)): s for n, s in STATUS.findall(text)}, text


def injuries():
    path = f"{D}/injury_changes.csv.gz"; have = old(path)
    et = pd.Timestamp.now("America/New_York").tz_localize(None)
    a = pd.Timestamp(have.day.max()) + pd.Timedelta(days=1) if len(have) else pd.Timestamp(SEASON - 1, 10, 20)
    out = []
    for day in pd.date_range(a, et.normalize() - pd.Timedelta(days=1)):
        with ThreadPoolExecutor(12) as ex: reps = [r for r in ex.map(report, pd.date_range(day + pd.Timedelta(hours=9), day + pd.Timedelta(hours=22), freq="15min")) if r]
        if reps and not out: print(reps[0][2][:600])
        last = None
        for t, now, _ in reps:   # the first report of a day is the starting point, not a change
            for n, s in now.items():
                if last is None or last.get(n) != s: out.append(dict(day=day.date(), t_et=t, player=n, was="" if last is None else last.get(n, "not listed"), status=s))
            last = {**(last or {}), **now}
        print(day.date(), len(reps), "reports", sum(o["day"] == day.date() for o in out), "rows", flush=True)
    if out: pd.concat([have, pd.DataFrame(out)]).to_csv(path, index=False)


KEEP = re.compile(r"basketball_(team_(full_game|first_half)_(spread|total|winner)|team_total_points|player_(points|rebounds|assists|threes|points_rebounds_assists))$")
N.HOURS = [48, 36, 24, 18, 12, 9, 6, 5, 4, 3, 2, 1.5, 1, 0.5, 0.25, 0]


def events(day):
    p = N.get("events", limit=100, tagSlug="nba", endDateMin=f"{day}T00:00:00Z", endDateMax=f"{day + dt.timedelta(2)}T12:00:00Z").get("events") or []
    ev = [N.get("events", slug=s).get("events") for s in sorted({e["slug"] for e in p}) if re.fullmatch(rf"nba-[a-z]+-[a-z]+-{day}", s)]
    return [(e[0], [m for m in e[0].get("markets") or [] if m.get("gameStartTime") and KEEP.match(m["sportsMarketType"])]) for e in ev if e]


def prices():
    os.makedirs(f"{D}/us_prices", exist_ok=True); N.S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=24))
    start = lambda m: int(dt.datetime.fromisoformat(m["gameStartTime"].replace("Z", "+00:00")).timestamp())
    hist = lambda m: N.get("price-history", symbol=m["slug"], fidelity=5, **{"timestamp.startTimestamp": start(m) - 49 * 3600, "timestamp.endTimestamp": start(m)}).get("history") or []
    for day in [d.date() for d in pd.date_range(dt.date(SEASON - 1, 10, 20), NOW.date() - dt.timedelta(1))]:
        path = f"{D}/us_prices/{day}.csv.gz"
        if os.path.exists(path): continue
        rows, paths = [], []
        ms = [(e, m) for e, x in events(day) for m in x]
        if sum(bool(m.get("closed")) for _, m in ms) < 0.9 * len(ms): print("not settled yet:", day); continue
        ms = [x for x in ms if x[1].get("closed")]
        with ThreadPoolExecutor(24) as ex: hs = list(ex.map(lambda x: hist(x[1]), ms))
        for (e, m), h in zip(ms, hs):
            t = [x["name"] for x in e["teams"]] + [None, None]
            rows.append({"event": e["slug"], "tip": m["gameStartTime"], "team1": t[0], "team2": t[1], "slug": m["slug"], "type": m["sportsMarketType"].removeprefix("basketball_"),
                         "title": m.get("title"), "line": m.get("line"), "won": pd.to_numeric(m["outcomePrices"].strip("[]").split(",")[0].strip('" ')), **N.at_hours(h, start(m))})
        if not rows: continue
        d = pd.DataFrame(rows); full = d[d.type.str.startswith("team_full_game")].dropna(subset=["l_6", "s_6"])   # main line = nearest 50c six hours out
        main = full.assign(k=(full.l_6 - full.s_6).abs() + 100 * (full.l_6 + full.s_6 > 115)).sort_values("k").drop_duplicates(["event", "type"]).slug
        for (e, m), h in zip(ms, hs):
            if m["slug"] in set(main):
                paths += [dict(event=e["slug"], slug=m["slug"], type=m["sportsMarketType"][25:], line=m.get("line"), min_to_tip=(start(m) - p["timestamp"]) // 60, long=p.get("longPrice"), short=p.get("shortPrice"))
                          for p in h if p["timestamp"] > start(m) - 12 * 3600]
        d.dropna(subset=["l_0", "s_0"], how="all").to_csv(path, index=False)
        if paths: pd.concat([old(f"{D}/paths.csv.gz"), pd.DataFrame(paths)]).to_csv(f"{D}/paths.csv.gz", index=False)
        print(day, d.event.nunique(), "games", len(d), "markets", flush=True)


def books(per_type=2, limit=110):
    """Markets nearest 50c of each type, for games 0-7 hours from tip-off. The book endpoint allows few calls, so games are taken in turn."""
    out = []
    for day in {(NOW - dt.timedelta(hours=8)).date(), NOW.date()}:
        for e, ms in random.sample(ev := events(day), len(ev)):
            h = (dt.datetime.fromisoformat(ms[0]["gameStartTime"].replace("Z", "+00:00")) - NOW).total_seconds() / 3600 if ms else 99
            if not 0.1 <= h <= 7: continue
            by = {}
            for m in ms:
                b, a = cents(m.get("bestBidQuote")), cents(m.get("bestAskQuote"))
                if None not in (a, b): by.setdefault(m["sportsMarketType"].removeprefix("basketball_"), []).append((abs((a + b) / 2 - 50), m["slug"], round(a - b, 1)))
            for typ, l in by.items():
                for off, slug, shown in sorted(l)[:per_type]:
                    if off > 25 or len(out) >= limit: continue
                    b = N.get(f"markets/{slug}/book").get("marketData") or {}; time.sleep(2)
                    o, s = [(cents(x["px"]), float(x["qty"])) for x in b.get("offers") or []], [(100 - cents(x["px"]), float(x["qty"])) for x in b.get("bids") or []]
                    out.append(dict(at=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), hours=round(h, 1), slug=slug, type=typ, shown=shown, ask=best(b.get("offers"), min)[0], ask_qty=best(b.get("offers"), min)[1],
                                    bid=best(b.get("bids"), max)[0], bid_qty=best(b.get("bids"), max)[1], long_15=fill(o), short_15=fill(s), long_50=fill(o, 50), short_50=fill(s, 50)))
    if out: pd.DataFrame(out).to_csv(f"{D}/books.csv", mode="a", header=not os.path.exists(f"{D}/books.csv"), index=False)
    print(len(out), "books")


if __name__ == "__main__":
    os.makedirs(D, exist_ok=True)
    assert STATUS.findall("Boston Celtics Brown, Jaylen Out Injury/Illness - Knee Porter Jr., Michael Questionable") == [("Brown, Jaylen", "Out"), ("Porter Jr., Michael", "Questionable")]
    globals()[sys.argv[1]]()
