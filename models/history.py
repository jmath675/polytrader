"""One-off downloads for the NHL and tennis models: results, stats and old betting lines -> data/nhl, data/tennis. Run by sports-history.yml.
A site whose robots.txt bars AI crawlers is skipped. Usage: python models/history.py nhl_odds nhl_games nhl_recent tennis tennis_prices"""
import datetime as dt, io, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from urllib import robotparser
from urllib.parse import urlparse
import pandas as pd, requests
S = requests.Session(); S.headers["User-Agent"] = "Mozilla/5.0"; ROBOTS = {}


def allowed(url):
    h = urlparse(url)
    if h.netloc not in ROBOTS:
        p = robotparser.RobotFileParser()
        try: r = S.get(f"{h.scheme}://{h.netloc}/robots.txt", timeout=30); p.parse(r.text.splitlines() if r.ok and "<html" not in r.text[:300].lower() else [])
        except requests.RequestException: p.parse([])
        ROBOTS[h.netloc] = p
    ok = all(ROBOTS[h.netloc].can_fetch(a, url) for a in ("ClaudeBot", "anthropic-ai", "*"))
    if not ok: print("ROBOTS bars", url)
    return ok


def get(url, **params):
    if not allowed(url): return None
    for i in range(4):
        try:
            r = S.get(url, params=params, timeout=90)
            if r.ok: return r
            if r.status_code in (403, 404): print("MISS", r.status_code, url[-70:]); return None
        except requests.RequestException: pass
        time.sleep(3 * 2 ** i)
    print("MISS", url[-70:])


def nhl_odds():
    """sportsbookreviewsonline.com: opening and closing moneyline and total, closing puck line, 2007-08 to 2021-22. Two rows a game (visitor, home), raw columns kept."""
    out = []
    for y in range(2007, 2023):
        n = f"{y}-{(y + 1) % 100:02d}"
        for u in (f"https://www.sportsbookreviewsonline.com/scoresoddsarchives/nhl/nhl%20odds%20{n}.xlsx", f"https://www.sportsbookreviewsonline.com/wp-content/uploads/sportsbookreviewsonline_com_737/nhl-odds-{n}.xlsx", f"https://www.sportsbookreviewsonline.com/scoresoddsarchives/nhl-odds-{n}/"):
            r = get(u)
            if r is None: continue
            try: t = pd.read_html(io.StringIO(r.text), header=0)[0] if u.endswith("/") else pd.read_excel(io.BytesIO(r.content))
            except Exception as x: print("BAD", n, u[-30:], repr(x)[:80]); continue
            out.append(t.assign(season=y + 1).rename(columns=str)); print("NHL odds", n, t.shape, list(map(str, t.columns))[:18]); break
    if out: pd.concat(out, ignore_index=True).to_csv("data/nhl/odds_old.csv.gz", index=False)


def nhl_games():
    """moneypuck.com: goals, shots and expected goals for every team-game since 2008-09."""
    r = get("https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv")
    if r is not None and "," in r.text[:200]:
        d = pd.read_csv(io.StringIO(r.text)); d = d[d.situation.isin(["all", "5on5"])]; keep = [c for c in d if c in ("team", "season", "gameId", "opposingTeam", "home_or_away", "gameDate", "situation", "playoffGame", "iceTime") or re.fullmatch(r"(xGoals|scoreVenueAdjustedxGoals|flurryScoreVenueAdjustedxGoals|shotAttempts|goals|highDangerxGoals|penalityMinutes)(For|Against)", c)]
        d[keep].to_csv("data/nhl/xg.csv.gz", index=False); print("xG", d[keep].shape, d.season.min(), d.season.max())


def nhl_recent(first=dt.date(2021, 10, 1)):
    """ESPN: score, starting date and each sportsbook's opening and closing moneyline, puck line and total, 2021-22 on."""
    def day(d):
        r = get("https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/scoreboard", dates=f"{d:%Y%m%d}"); out = []
        for e in (r.json().get("events") or [] if r is not None else []):
            c = e["competitions"][0]; t = {x["homeAway"]: x for x in c["competitors"]}
            out.append(dict(event_id=e["id"], start=e["date"], type=e["season"]["type"], status=c["status"]["type"]["name"], periods=c["status"].get("period"), **{f"{h}{k}": v for h, x in t.items() for k, v in (("", x["team"]["abbreviation"]), ("_goals", x.get("score")))}))
        return out
    def odds(g):
        r = get(f"https://sports.core.api.espn.com/v2/sports/hockey/leagues/nhl/events/{g['event_id']}/competitions/{g['event_id']}/odds"); out = []
        american = lambda q, *k: next((v for v in [((q.get(a) or {}).get("american")) for a in k] if v is not None), None)
        for o in (r.json().get("items") or [] if r is not None else []):
            x = {**g, "book": (o.get("provider") or {}).get("name"), "total": o.get("overUnder"), "spread": o.get("spread"), "over": o.get("overOdds"), "under": o.get("underOdds")}
            for w in ("open", "close"):
                x[f"{w}_total"], x[f"{w}_over"], x[f"{w}_under"] = [american((o.get(w) or {}), k) for k in ("total", "over", "under")]
                for h in ("home", "away"):
                    q = (o.get(h + "TeamOdds") or {}); z = q.get(w) or {}; x[f"{w}_{h}_ml"], x[f"{w}_{h}_spread"], x[f"{w}_{h}_spread_odds"] = [american(z, k) for k in ("moneyLine", "pointSpread", "spread")]
                    x[f"{h}_ml"], x[f"{h}_spread_odds"] = q.get("moneyLine"), q.get("spreadOdds")
            out.append(x)
        return out
    today = dt.datetime.now(dt.timezone.utc).date(); days = [d for d in (first + dt.timedelta(n) for n in range((today - first).days)) if d.month not in (7, 8, 9)]
    with ThreadPoolExecutor(6) as ex:
        G = [x for q in ex.map(day, days) for x in q]; print("NHL ESPN games", len(G)); G = list({g["event_id"]: g for g in G if g["type"] in (2, 3)}.values())
        d = pd.DataFrame([x for q in ex.map(odds, G) for x in q])
    d.to_csv("data/nhl/lines_recent.csv.gz", index=False); print("NHL recent", d.event_id.nunique(), "games", d.groupby(d.start.str[:4]).open_home_ml.agg(["size", "count"]).to_dict(), d.book.value_counts().head(6).to_dict())


def nhl_goalies():
    """github.com/sportsdataverse/fastRhockey-data: every goalie's shots and saves by game, 2010-11 to 2023-24 (last one partial)."""
    out = []
    for y in range(2011, 2025):
        r = get(f"https://raw.githubusercontent.com/sportsdataverse/fastRhockey-data/main/nhl/player_box/csv/player_box_{y}.csv.gz")
        if r is None: continue
        d = pd.read_csv(io.BytesIO(r.content), compression="gzip", low_memory=False); d = d[d.goalie_stats_time_on_ice.notna()]; m = d.goalie_stats_time_on_ice.str.split(":", expand=True).astype(float)
        out.append(pd.DataFrame({"game_id": d.game_id, "season": y, "side": d.home_away, "goalie": d.player_id, "name": d.player_full_name, "min": (m[0] + m[1] / 60).round(1), "shots": d.goalie_stats_shots, "saves": d.goalie_stats_saves}))
    d = pd.concat(out); d.to_csv("data/nhl/goalies.csv.gz", index=False); print("NHL goalies", d.shape, d.groupby("season").game_id.nunique().to_dict())


def tennis():
    """Main-tour matches with set scores, rankings, surface and match-winner odds (tennis-data.co.uk's yearly files, mirrored in github.com/narvall018/tennis_modele)."""
    for tour in ("atp", "wta"):
        r = get(f"https://raw.githubusercontent.com/narvall018/tennis_modele/HEAD/data/{tour}_tennis.csv"); d = pd.read_csv(io.BytesIO(r.content), low_memory=False)
        d = d[["Tournament", "Date", "Series", "Court", "Surface", "Round", "Best of", "Player_1", "Player_2", "Winner", "Rank_1", "Rank_2", "Pts_1", "Pts_2", "Score", "Status", "Avg_1", "Avg_2", "Pinnacle_1", "Pinnacle_2", "B365_1", "B365_2"]]
        d.to_csv(f"data/tennis/{tour}.csv.gz", index=False); print("tennis", tour, d.shape, d.Date.min(), d.Date.max(), "with odds", (d.B365_1 > 1).sum())


def tennis_prices(first=dt.date(2026, 7, 1)):
    """Polymarket US: prices to buy each side of every ATP and WTA singles match, game spread and game total, by hours before the match."""
    sys.path.insert(0, "models/nfl"); import us_prices as N
    N.HOURS = [24, 18, 12, 9, 6, 4, 3, 2, 1, 0.5, 0]; slugs = set(); today = dt.datetime.now(dt.timezone.utc).date()
    for tag in ("atp", "wta"):
        d = first
        while d < today:
            off = 0
            while True:
                p = N.get("events", limit=100, offset=off, tagSlug=tag, endDateMin=f"{d}T00:00:00Z", endDateMax=f"{d + dt.timedelta(3)}T00:00:00Z").get("events") or []
                slugs |= {e["slug"] for e in p if re.fullmatch(rf"(aec-)?{tag}-[a-z0-9]+-[a-z0-9]+-\d{{4}}-\d\d-\d\d", e["slug"])}; off += 100
                if len(p) < 100: break
            d += dt.timedelta(3)
    print("tennis events", len(slugs)); keep = ("tennis_match_winner", "tennis_match_games_spread", "tennis_match_total_games", "tennis_match_sets_spread")
    def row(a):
        e, m = a; start = int(dt.datetime.fromisoformat(m["gameStartTime"].replace("Z", "+00:00")).timestamp())
        h = N.get("price-history", symbol=m["slug"], fidelity=5, **{"timestamp.startTimestamp": start - 25 * 3600, "timestamp.endTimestamp": start}); t = [x["name"] for x in e.get("teams") or []] + [None, None]
        return {"event": e["slug"], "name": e.get("title"), "start": m["gameStartTime"], "team1": t[0], "team2": t[1], "slug": m["slug"], "type": m["sportsMarketType"][7:], "title": m.get("title"), "line": m.get("line"), "won": pd.to_numeric(m["outcomePrices"].strip("[]").split(",")[0].strip('" ')), **N.at_hours(h.get("history") or [], start)}
    with ThreadPoolExecutor(16) as ex:
        ev = [e[0] for e in ex.map(lambda s: N.get("events", slug=s).get("events"), sorted(slugs)) if e]
        ms = [(e, m) for e in ev if any(m["sportsMarketType"] == keep[1] for m in e.get("markets") or []) for m in e["markets"] if m["sportsMarketType"] in keep and m.get("gameStartTime") and m.get("closed")]
        print("events with game spreads", len({e["slug"] for e, _ in ms}), "markets", len(ms)); d = pd.DataFrame(list(ex.map(row, ms)))
    if len(d): d.to_csv("data/tennis/us_prices.csv.gz", index=False); print(d.type.value_counts().to_dict(), d.start.min(), d.start.max())



def tennis_events(first=dt.date(2026, 6, 20)):
    """Polymarket US: tournament, round and final score of every ATP and WTA singles match -> data/tennis/us_events.csv.gz (keeps form current after the yearly files end)."""
    sys.path.insert(0, "models/nfl"); import us_prices as N
    today = dt.datetime.now(dt.timezone.utc).date(); days = [first + dt.timedelta(n) for n in range((today - first).days + 1)]
    def day(a):
        tag, d = a; off, out = 0, {}
        while True:
            p = N.get("events", limit=100, offset=off, tagSlug=tag, endDateMin=f"{d}T00:00:00Z", endDateMax=f"{d + dt.timedelta(1)}T00:00:00Z").get("events") or []
            for e in p:
                if not re.fullmatch(rf"{tag}-[a-z0-9]+-[a-z0-9]+-\d{{4}}-\d\d-\d\d", e["slug"]): continue
                v = e.get("eventState") or {}; t = v.get("tennisState") or {}; n = [x["name"] for x in e.get("teams") or []] + [None, None]; m = next((m for m in e.get("markets") or [] if m["sportsMarketType"] == "tennis_match_winner"), {})
                out[e["slug"]] = dict(event=e["slug"], start=e.get("startTime"), finished=e.get("finishedTimestamp"), ended=e.get("ended"), team1=n[0], team2=n[1], tournament=t.get("tournamentName"), round=t.get("round"), score=e.get("score"), won=m.get("outcomePrices"),
                                      sets="|".join(f"{(q['scores'] or [{}])[0].get('competitorId')}:" + "-".join(str(z.get("score", 0)) for z in q["scores"]) for q in v.get("periodScores") or [] if q.get("scores")), ids="|".join(str(x.get("id")) for x in e.get("teams") or []))
            off += 100
            if len(p) < 100: return out
    with ThreadPoolExecutor(12) as ex: E = {k: v for o in ex.map(day, [(t, d) for t in ("atp", "wta") for d in days]) for k, v in o.items()}
    d = pd.DataFrame(E.values()); d.to_csv("data/tennis/us_events.csv.gz", index=False); print("tennis events", len(d), "with score", d.score.notna().sum(), "with tournament", d.tournament.notna().sum(), d.start.min(), d.start.max())



def tennis_pinnacle(src="https://raw.githubusercontent.com/sumeetamin/tennis-history-data/HEAD/data/odds/atp_wta_match_odds.csv"):
    """Pinnacle opening and closing odds, surface and score for every ATP, WTA and Challenger singles match since 2021 -> data/tennis/pinnacle.csv.gz.
    Valuebetennis odds via github.com/sumeetamin/tennis-history-data, CC BY 4.0. Refreshed there daily."""
    d = pd.read_csv(src, low_memory=False); d = d[(d.categorie != "ITF") & d.score.notna() & d.vainqueur_id.notna()]
    o = pd.DataFrame({"start": d.date, "tour": d.genre, "level": d.categorie, "tournament": d.tournoi, "surface": d.surface.str.split().str[0].map({"dur": "Hard", "terre": "Clay", "gazon": "Grass", "moquette": "Hard"}), "p1": d.joueur1, "p2": d.joueur2, "won": (d.vainqueur_id == d.joueur1_id) * 1, "score": d.score,
                      "open1": d.cote1_ouverture, "open2": d.cote2_ouverture, "close1": d.cote1_cloture, "close2": d.cote2_cloture})
    o.to_csv("data/tennis/pinnacle.csv.gz", index=False); print("pinnacle", len(o), o.start.min(), o.start.max(), o.isna().mean().round(2).to_dict())



def us_games(tag, first, last, out, hours):
    """Polymarket US: prices to buy each side of every full-game market (winner, spread, total) of a league, by hours before the game, one row a market, as in models/cbb/us_prices.py."""
    sys.path.insert(0, "models/nfl"); import us_prices as N
    N.HOURS = hours; N.S.mount("https://", N.requests.adapters.HTTPAdapter(pool_maxsize=24)); days = [first + dt.timedelta(n) for n in range((last - first).days + 1)]
    def slugs(d):
        off, o = 0, {}
        while True:
            p = N.get("events", limit=100, offset=off, tagSlug=tag, endDateMin=f"{d}T00:00:00Z", endDateMax=f"{d + dt.timedelta(1)}T00:00:00Z").get("events") or []
            o |= {e["slug"]: e for e in p if re.fullmatch(rf"(aec-)?{tag}-[a-z0-9]+-[a-z0-9]+-\d{{4}}-\d\d-\d\d", e["slug"])}; off += 100
            if len(p) < 100: return o
    def row(a):
        e, m, kind = a; start = int(dt.datetime.fromisoformat(m["gameStartTime"].replace("Z", "+00:00")).timestamp()); t = [x["name"] for x in e.get("teams") or []] + [None, None]
        h = N.get("price-history", symbol=m["slug"], fidelity=5, **{"timestamp.startTimestamp": start - 49 * 3600, "timestamp.endTimestamp": start})
        return {"event": e["slug"], "tip": m["gameStartTime"], "team1": t[0], "team2": t[1], "slug": m["slug"], "type": kind, "title": m.get("title"), "line": m.get("line"), "won": pd.to_numeric(m["outcomePrices"].strip("[]").split(",")[0].strip('" ')), **N.at_hours(h.get("history") or [], start)}
    def kind(m):
        k = m["sportsMarketType"]
        if re.search("half|quarter|period|player|team_total|points|race|overtime", k): return None
        return "winner" if k == "moneyline" or k.endswith("full_game_winner") else "spread" if "spread" in k else "total" if "total" in k else None
    with ThreadPoolExecutor(24) as ex:
        S = {k: v for o in ex.map(slugs, days) for k, v in o.items()}; ev = list(ex.map(lambda s: (N.get("events", slug=s).get("events") or [S[s]])[0], sorted(S)))      # before March 2026 only the listing is left, with the winner market
        seen = pd.Series([m["sportsMarketType"] for e in ev for m in e.get("markets") or []]).value_counts()
        ms = [(e, m, kind(m)) for e in ev for m in e.get("markets") or [] if kind(m) and m.get("gameStartTime") and m.get("closed")]; print(tag, len(ev), "games", len(ms), "markets", seen.head(12).to_dict(), flush=True)
        d = pd.DataFrame(list(ex.map(row, ms))).dropna(subset=["l_0", "s_0"], how="all")
    d.to_csv(out, index=False); print("saved", len(d), d.type.value_counts().to_dict(), d.tip.min(), d.tip.max())


def nhl_us(): us_games("nhl", dt.date(2025, 10, 28), dt.datetime.now(dt.timezone.utc).date(), "data/nhl/us_prices.csv.gz", [48, 36, 24, 18, 12, 9, 6, 4, 3, 2, 1, .5, 0])
def cbb_us(): us_games("cbb", dt.date(2025, 11, 1), dt.date(2026, 4, 10), "data/cbb/us_prices_2026.csv.gz", [48, 36, 27, 24, 21, 18, 15, 12, 9, 6, 5, 4, 3, 2, 1, .5, 0])



def tennis_kalshi(first="2026-04-01", last="2026-07-01", only=None):
    """Kalshi's ATP game spreads and match winners from before Polymarket US listed spreads (Jul 2026), in the columns of data/tennis/us_prices.csv.gz.
    Kalshi's own start times are hours off, so the start is Polymarket US's for the same match; a match without one is left out."""
    sys.path[:0] = ["models/nfl", "models/tennis"]; import us_prices as N, model as T
    H = [12, 9, 6, 4, 3, 2, 1, 0]; ts = lambda x: int(dt.datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp()); http, gone = requests.Session(), []
    def get(path, **q):
        for i in range(12):
            r = http.get("https://api.elections.kalshi.com/trade-api/v2/historical/" + path, params=q, timeout=30)
            if r.status_code == 404: gone.append(path); return {}
            if r.status_code != 429 and r.status_code < 500: r.raise_for_status(); return r.json()
            time.sleep(min(1.5 ** i, 15))
        raise RuntimeError(path)
    ms, c = [], None
    while True:
        j = get("markets", series_ticker="KXATPGSPREAD", limit=1000, **({"cursor": c} if c else {})); ms += j["markets"]; c = j.get("cursor")
        if not c: break
    ms = [m for m in ms if first <= m["close_time"] < last]; g = {}
    for m in ms: g.setdefault(m["event_ticker"], []).append(m)
    def day(d):
        o, off = [], 0
        while True:
            p = N.get("events", limit=100, offset=off, tagSlug="atp", endDateMin=f"{d}T00:00:00Z", endDateMax=f"{d + dt.timedelta(1)}T00:00:00Z").get("events") or []; off += 100
            for e in p:
                m = next((m for m in e.get("markets") or [] if m["sportsMarketType"] in ("moneyline", "tennis_match_winner") and m.get("gameStartTime")), None); t = [x["name"] for x in e.get("teams") or []]
                if m and len(t) == 2: o.append((e["slug"].removeprefix("aec-"), ts(m["gameStartTime"]), *t))
            if len(p) < 100: return o
    a, b = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    with ThreadPoolExecutor(12) as ex: U = sorted({x for o in ex.map(day, [a + dt.timedelta(n) for n in range((b - a).days + 3)]) for x in o})
    d = T.matches(); known = {T.clean(p): p for p in pd.concat([d.p1, d.p2]).unique()}; ids = lambda x, y: tuple(map(str, T.seat([x, y], ["atp"] * 2, known))); near = {}
    for x in U: near.setdefault(frozenset(ids(*x[2:])), []).append(x)
    games = []
    for k, v in g.items():
        rule = v[0]["rules_primary"]; one, two = re.search(r"in the (.+?) vs (.+?) professional", rule).groups(); end = ts(v[0]["close_time"]); hit = [x for x in near.get(frozenset(ids(one, two)), []) if end - 30 * 3600 < x[1] < end]
        where = re.search(r"match in the \d{4} (.+?), then", rule)[1]
        if hit: x = max(hit, key=lambda x: x[1]); games.append((k, v, one, two, x[1], x[0], where))
    print("Kalshi matches", len(g), "with a start time", len(games), flush=True); games = games[:only]
    def quote(ticker, start, flip):
        """Cents to buy yes and no by hour, from the last hourly quote at or before it; flip swaps the two."""
        c = sorted(get(f"markets/{ticker}/candlesticks", start_ts=start - 25 * 3600, end_ts=start, period_interval=60).get("candlesticks") or [], key=lambda c: c["end_period_ts"]); o = {}
        for h in H:
            q = [x for x in c if x["end_period_ts"] <= start - h * 3600]; f = lambda k: q[-1].get(k, {}).get("close") if q else None; ask, bid = f("yes_ask"), f("yes_bid")
            y, n = (None if ask is None else round(100 * float(ask), 1)), (None if bid is None else round(100 - 100 * float(bid), 1)); o[f"l_{h}"], o[f"s_{h}"] = (n, y) if flip else (y, n)
        return o
    def row(a):
        (k, v, one, two, start, event, where), m = a; base = dict(event=event, start=dt.datetime.fromtimestamp(start, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), team1=one, team2=two, minutes=round((ts(v[0]["close_time"]) - start) / 60), tournament=re.split(r" Qualif| Round| Quarter| Semi| Final", where)[0], bo5=bool(re.search("Open|Wimbledon", where)) and "Qualif" not in where)
        first = f"in favor of {one} " in (m or v[0])["rules_primary"]; t = (m or v[0])["ticker"]
        if m is None: t = re.sub(r"\d+$", "", t).replace("KXATPGSPREAD", "KXATPMATCH"); return base | dict(slug=t, type="match_winner") | quote(t, start, not first)
        won = {"yes": 1.0, "no": 0.0}.get(m["result"], float(m.get("settlement_value_dollars") or "nan")); x = float(m["floor_strike"])
        return base | dict(slug=t, type="match_games_spread", title=m["title"], line=-x if first else x, won=won if first else 1 - won) | quote(t, start, not first)
    with ThreadPoolExecutor(4) as ex: o = pd.DataFrame(list(ex.map(row, [(x, m) for x in games for m in [None] + x[1]])))
    o.to_csv("data/tennis/kalshi_prices.csv.gz", index=False); print("saved", len(o), o.event.nunique(), "matches", o.start.min(), o.start.max(), "| price files not found:", len(gone), "| winner quoted 1h before:", int((o.type.eq("match_winner") & o.l_1.notna()).sum()))


if __name__ == "__main__":
    for f in sys.argv[1:]:
        try: globals()[f]()
        except Exception as x: print("FAILED", f, repr(x)[:300])
