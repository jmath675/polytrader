"""One-off downloads for the NHL and tennis models: results, stats and old betting lines -> data/nhl, data/tennis. Run by sports-history.yml.
A site whose robots.txt bars AI crawlers is skipped. Usage: python models/history.py nhl_odds nhl_games nhl_recent tennis tennis_prices"""
import datetime as dt, io, os, re, sys, time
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
    """api.nhle.com: every team-game (goals, shots, power plays) and goalie-game since 2005-06. moneypuck.com: expected goals for every team-game."""
    base = "https://api.nhle.com/stats/rest/en/"
    def page(a):
        kind, season, start = a; r = get(base + kind, isAggregate="false", isGame="true", start=start, limit=100, sort='[{"property":"gameId","direction":"ASC"},{"property":"%s","direction":"ASC"}]' % ("teamId" if kind[0] == "t" else "playerId"), cayenneExp=f"seasonId={season} and gameTypeId in (2,3)")
        return r.json() if r is not None else {"data": [], "total": 0}
    for kind, name in (("team/summary", "team_games"), ("goalie/summary", "goalie_games")):
        out = []
        for y in range(2005, 2027):
            s = f"{y}{y + 1}"; first = page((kind, s, 0)); n = first.get("total") or 0; rows = list(first["data"])
            with ThreadPoolExecutor(4) as ex: rows += [x for p in ex.map(page, [(kind, s, k) for k in range(100, n, 100)]) for x in p["data"]]
            print("NHL", name, s, len(rows), "of", n); out.append(pd.DataFrame(rows).assign(season=y + 1))
        pd.concat(out, ignore_index=True).to_csv(f"data/nhl/{name}.csv.gz", index=False)
    r = get("https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv")
    if r is not None and "," in r.text[:200]:
        d = pd.read_csv(io.StringIO(r.text)); d = d[d.situation.isin(["all", "5on5"])]; keep = [c for c in d if c in ("team", "season", "gameId", "opposingTeam", "home_or_away", "gameDate", "situation", "playoffGame", "iceTime") or re.fullmatch(r"(xGoals|scoreVenueAdjustedxGoals|flurryScoreVenueAdjustedxGoals|shotAttempts|goals|highDangerxGoals|penalityMinutes)(For|Against)", c)]
        d[keep].to_csv("data/nhl/xg.csv.gz", index=False); print("xG", d[keep].shape, d.season.min(), d.season.max())


def nhl_recent(first=dt.date(2018, 10, 1)):
    """Action Network: the last line before each game since 2018-19, and the opener (book 30) where they kept it, from about late 2024."""
    def day(d):
        r = get("https://api.actionnetwork.com/web/v2/scoreboard/nhl", bookIds="15,30,68,69", date=f"{d:%Y%m%d}"); out = []
        for g in (r.json().get("games") or [] if r is not None else []):
            t = {x["id"]: x["abbr"] for x in g["teams"]}; b = g.get("boxscore") or {}; go = b.get("goalies") or {}
            x = dict(game=g["id"], start=g["start_time"], status=g["status"], type=g.get("type"), home=t.get(g["home_team_id"]), away=t.get(g["away_team_id"]), home_goals=b.get("total_home_points"), away_goals=b.get("total_away_points"), periods=len(b.get("linescore") or []),
                     home_goalie=((go.get("home") or {}).get("starting_id")), away_goalie=((go.get("away") or {}).get("starting_id")), **{"c_" + k: v for k, v in ((b.get("latest_odds") or {}).get("game") or {}).items()})
            for bk, nm in (("30", "o"), ("15", "avg"), ("68", "b68"), ("69", "b69")):
                for k, v in (((g.get("markets") or {}).get(bk) or {}).get("event") or {}).items():
                    if k in ("spread", "total", "moneyline"):
                        for q in v: x[f"{nm}_{k}_{q['side']}"], x[f"{nm}_{k}_{q['side']}_line"] = q.get("odds"), q.get("value")
            out.append(x)
        return out
    today = dt.datetime.now(dt.timezone.utc).date(); days = [d for d in (first + dt.timedelta(n) for n in range((today - first).days)) if d.month not in (8,) or d.year == 2020]
    with ThreadPoolExecutor(6) as ex: d = pd.DataFrame([x for q in ex.map(day, days) for x in q])
    d.drop_duplicates("game").to_csv("data/nhl/lines_recent.csv.gz", index=False); print("NHL recent", len(d), "closing", d.c_total.notna().sum(), "openers", d.get("o_moneyline_home", pd.Series(dtype=float)).notna().sum())


def tennis():
    """tennis-data.co.uk: every main-tour match with set scores, surface, ranking and match-winner odds (ATP 2001 on, WTA 2007 on)."""
    for tour, first in (("atp", 2001), ("wta", 2007)):
        out = []
        for y in range(first, 2027):
            for e in ("xlsx", "xls"):
                r = get(f"http://www.tennis-data.co.uk/{y}{'w' if tour == 'wta' else ''}/{y}.{e}")
                if r is None: continue
                try: t = pd.read_excel(io.BytesIO(r.content))
                except Exception as x: print("BAD", tour, y, repr(x)[:80]); continue
                out.append(t.assign(year=y).rename(columns=lambda c: str(c).strip())); print("tennis", tour, y, t.shape); break
            time.sleep(1)
        if out: pd.concat(out, ignore_index=True).to_csv(f"data/tennis/{tour}.csv.gz", index=False)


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
                slugs |= {e["slug"] for e in p if re.fullmatch(rf"{tag}-[a-z0-9]+-[a-z0-9]+-\d{{4}}-\d\d-\d\d", e["slug"])}; off += 100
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


if __name__ == "__main__":
    for f in sys.argv[1:]:
        try: globals()[f]()
        except Exception as x: print("FAILED", f, repr(x)[:300])
