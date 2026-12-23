"""Paper-track the CBB model and the seven NFL rules (Dec 21, user: "add paper tracking for both"). No real orders.

Hourly job (.github/workflows/model-bets.yml). One row per bet in state/model_bets.csv, totals in state/model_summary.csv.
CBB  cbb_early (v2 model) and cbb_early_v3 (v3, since Dec 21): 18-27h before tip, spread rung nearest 50c, bet the side the model prices 8c+ above the mid. Same test as
     the backtest, which used mids. Early books are often 20c+ wide, so the summary also has cbb_early_bettable: only the
     bets where the model still had an edge after paying the real ask and the fee.
NFL (3-7h before kickoff):
  nfl_wind       forecast 15+ mph at an outdoor stadium: under, total nearest 50c
  nfl_weather    outdoor stadium, forecast wind averaging 10+ mph or 1+ mm of rain/snow from kickoff to 3 hours later: same under
                 (since Dec 22; overlaps nfl_wind, so it stays out of nfl_three_spots)
  nfl_returners  more snap-weighted starters listed Questionable after two straight weeks Out: that team's spread
  nfl_lookahead  favorite of 7+ in a non-division game with a division game next: the dog's spread
  nfl_special    top-10% special teams EPA edge, season to date through last week: that team's spread (since week 16 of 2026, `nfl_special_teams`)
  nfl_ladder     spread rungs 5c+ away from a curve fitted to the game's other rungs: the cheap side
  nfl_longshot   spread rungs priced 3-20c: the other side
Price paid = Polymarket US ask when that line is listed there, else the international ask, plus the US taker fee.
Usage: python -m models.model_bets"""
import csv, datetime as dt, json, os, re, sys
from math import erf
import numpy as np, pandas as pd
from shared import US_TAKER_FEE, api, us

BETS, SUMMARY = "state/model_bets.csv", "state/model_summary.csv"
FIELDS = ["placed_utc", "sport", "rule", "event_slug", "start_utc", "hours_out", "market_id", "pick", "side", "model_p",
          "mid", "book_spread", "ask", "ask_shares", "us_ask", "venue", "price", "last_mid", "status", "payout", "pnl"]
CBB_SD, CBB_EDGE = 11.19, 0.08                    # SD from models/cbb/predict.py
SPECIAL_EDGE = 0.813                              # top 10% of edges in 1999-2016
MAX_SPREAD, CBB_MAX_SPREAD = 0.10, 0.25           # wider books have no usable mid
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download"
SCHEDULE = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
# Outdoor home stadiums only. Retractable roofs are skipped: nflverse doesn't say open or closed before the game.
STADIUMS = {"BAL": (39.278, -76.623), "BUF": (42.774, -78.787), "CAR": (35.226, -80.853), "CHI": (41.862, -87.617),
            "CIN": (39.095, -84.516), "CLE": (41.506, -81.700), "DEN": (39.744, -105.020), "GB": (44.501, -88.062),
            "JAX": (30.324, -81.637), "KC": (39.049, -94.484), "MIA": (25.958, -80.239), "NE": (42.091, -71.264),
            "NYG": (40.814, -74.074), "NYJ": (40.814, -74.074), "PHI": (39.901, -75.168), "PIT": (40.447, -80.016),
            "SEA": (47.595, -122.332), "SF": (37.403, -121.970), "TB": (27.976, -82.503), "TEN": (36.166, -86.771),
            "WAS": (38.908, -76.864)}


def fee(p): return US_TAKER_FEE * p * (1 - p)
def p_cover(margin, line): return 0.5 * (1 + erf((margin + line) / CBB_SD / 2 ** 0.5))


# ---- markets ---------------------------------------------------------------
def rungs(event, max_spread=MAX_SPREAD):
    """Full-game spread and total markets with a usable two-sided book. mid is the price of outcome 0."""
    out = []
    for m in event.get("markets") or []:
        kind = m.get("sportsMarketType")
        q = re.match(r"Spread: (.+) \(([-+]?[\d.]+)\)$", m["question"]) if kind == "spreads" else \
            re.search(r"()O/U ([\d.]+)$", m["question"]) if kind == "totals" else None
        bid, ask = m.get("bestBid"), m.get("bestAsk")
        if not q or m.get("closed") or not bid or not ask or not 0 <= ask - bid <= max_spread + 1e-9:
            continue
        outs = json.loads(m["outcomes"])
        if outs[0] != (q[1] if kind == "spreads" else "Over"):
            continue
        out.append({"kind": kind, "line": float(q[2]), "outs": outs, "tokens": json.loads(m["clobTokenIds"]),
                    "mid": (bid + ask) / 2, "book_spread": ask - bid, "market_id": m["id"], "slug": m["slug"],
                    "start": m.get("gameStartTime"), "home": "-spread-home-" in m["slug"]})
    return out


def main_rung(rs, kind):
    rs = [r for r in rs if r["kind"] == kind and 0.3 <= r["mid"] <= 0.7]
    return min(rs, key=lambda r: abs(r["mid"] - 0.5) + r["book_spread"]) if rs else None


def games(tag, pattern, now, lo, hi):
    """[(event, start, hours to start)] for games starting lo-hi hours from now."""
    f = lambda h: (now + dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, off = [], 0
    while True:
        # event end dates can be a placeholder hour, so search a day wide and filter on the real start time
        page = api.get(f"{api.GAMMA}/events", {"tag_slug": tag, "closed": "false", "limit": 100, "offset": off,
                                               "end_date_min": f(lo - 24), "end_date_max": f(hi + 24)})
        for e in page:
            t = next((m["gameStartTime"] for m in e.get("markets") or [] if m.get("gameStartTime")), None)
            if t and re.match(pattern, e["slug"]):
                t = pd.Timestamp(t).tz_convert("UTC")
                h = (t - now).total_seconds() / 3600
                if lo <= h <= hi:
                    out.append((e, t, h))
        off += 100
        if len(page) < 100:
            return out


# ---- CBB -------------------------------------------------------------------
def cbb_picks(now):
    sys.path.insert(0, "models/cbb")
    import pm_cbb
    G = [(e, t, h, main_rung(rungs(e, CBB_MAX_SPREAD), "spreads")) for e, t, h in games("ncaa-basketball", r"cbb-[a-z0-9]+-[a-z0-9]+-\d{4}-\d\d-\d\d$", now, 18, 27)]
    G = [g for g in G if g[3]]
    if not G:
        return []
    preds = pd.read_csv("state/cbb_preds.csv", dtype={"event_id": str})
    m = pm_cbb.match(pd.DataFrame([{"team": r["outs"][0], "other": r["outs"][1], "tip": t} for _, t, _, r in G]), preds)
    preds = preds.drop_duplicates("event_id").set_index("event_id")
    v3 = preds.pred_margin.mask(preds.small_school) if "small_school" in preds else preds.pred_margin   # not part of the test
    out = []
    for rule, margin in (("cbb_early", preds.pred_margin_v2), ("cbb_early_v3", v3)):
        for (e, t, h, r), eid, home in zip(G, m.event_id, m.team_is_home):
            if eid is None or pd.isna(eid) or pd.isna(margin[eid]):
                continue
            p = p_cover(margin[eid] if home else -margin[eid], r["line"])
            if abs(p - r["mid"]) >= CBB_EDGE:
                side = 0 if p > r["mid"] else 1
                out.append((rule, e, t, h, r, side, p if side == 0 else 1 - p))
    return out


# ---- NFL -------------------------------------------------------------------
def returners(season, week, inj, snaps, ids):
    """{team: summed recent snap share of players Questionable now after being Out the last two weeks}.
    Same definition as the backtest (models/nfl/lab/availability/run.py)."""
    i = inj[inj.game_type == "REG"].drop_duplicates(["week", "team", "gsis_id"])
    st = lambda w, s: set(i[(i.week == w) & (i.report_status == s)][["team", "gsis_id"]].itertuples(index=False, name=None))
    back = st(week, "Questionable") & st(week - 1, "Out") & st(week - 2, "Out")
    s = snaps[(snaps.game_type == "REG") & ((snaps.season < season) | (snaps.week < week))]
    s = s.merge(ids, left_on="pfr_player_id", right_on="pfr_id").sort_values(["season", "week"])
    share = s.assign(sh=s[["offense_pct", "defense_pct"]].max(axis=1)).groupby("gsis_id").sh.apply(lambda x: x.tail(4).mean())
    out = {}
    for team, pid in back:
        out[team] = out.get(team, 0) + float(share.get(pid, 0))
    return out


def lookahead(g, sched):
    """'home'/'away' = the dog to bet, or None. spread_line is positive when the home team is favored."""
    if g.div_game == 1 or pd.isna(g.spread_line) or abs(g.spread_line) < 7:
        return None
    fav, dog = (g.home_team, "away") if g.spread_line > 0 else (g.away_team, "home")
    nxt = sched[(sched.season == g.season) & (sched.gameday > g.gameday) & ((sched.home_team == fav) | (sched.away_team == fav))]
    return dog if len(nxt) and nxt.sort_values("gameday").iloc[0].div_game == 1 else None


def special_edges(st, sched, season, week):
    """{team: special teams edge over this week's opponent}. st = special teams EPA per game_id and posteam.
    Same definition as the backtest (models/nfl/tests/nfl_angles.py): this season so far plus last season as 4 games,
    ranked within the week, own offense + what the opponent allows, minus the reverse."""
    x = st[(st.season == season - 1) | ((st.season == season) & (st.week < week))]
    both = x.merge(x[["game_id", "posteam", "st_epa"]], on="game_id", suffixes=("", "_vs")).query("posteam != posteam_vs")
    now, last = both[both.season == season].groupby("posteam"), both[both.season < season].groupby("posteam")
    cols = ["st_epa", "st_epa_vs"]
    g = sched[(sched.season == season) & (sched.week == week)]
    playing = [t for t in [*g.home_team, *g.away_team] if now.size().get(t, 0) >= 3]
    rate = (now[cols].sum() + 4 * last[cols].mean()).div(now.size() + 4, axis=0).reindex(playing).rank(pct=True)
    net = rate.st_epa - rate.st_epa_vs
    return {t: net[t] - net[o] for h, a in zip(g.home_team, g.away_team) if h in net and a in net for t, o in ((h, a), (a, h))}


def special_teams(season):
    """st table for special_edges: last season from the repo, this season from play-by-play."""
    cols = ["game_id", "season", "week", "posteam"]
    p = pd.read_csv(f"{NFLVERSE}/pbp/play_by_play_{season}.csv.gz", usecols=cols + ["special", "epa"], low_memory=False)
    this = p.assign(st_epa=p.epa.where(p.special == 1)).groupby(cols).st_epa.sum().reset_index()
    old = pd.read_csv("data/nfl/team_extra.csv.gz", usecols=cols + ["st_epa"])
    return pd.concat([old[old.season == season - 1], this])


def ladder(rs):
    """[(rung, side)] for spread rungs 5c+ from a logistic curve fitted to the game's other rungs (10-90c only)."""
    pts = []
    for r in rs:   # P(home margin > h)
        h, s = (-r["line"], r["mid"]) if r["home"] else (r["line"], 1 - r["mid"])
        if r["kind"] == "spreads" and 0.03 <= s <= 0.97:
            pts.append((h, s, r))
    if len(pts) < 8:
        return []
    x = np.array([p[0] for p in pts]); s = np.array([p[1] for p in pts]); y = np.log(s / (1 - s))
    out = []
    for i, (_, si, r) in enumerate(pts):
        k = np.arange(len(pts)) != i
        b, a = np.polyfit(x[k], y[k], 1)
        gap = 1 / (1 + np.exp(-(b * x[i] + a))) - si
        if abs(gap) >= 0.05 and 0.1 <= si <= 0.9:
            out.append((r, 0 if (gap > 0) == r["home"] else 1))
    return out


def wind_mph(team, start):
    lat, lon = STADIUMS[team]
    d = start.strftime("%Y-%m-%d")
    j = api.get("https://api.open-meteo.com/v1/forecast", {"latitude": lat, "longitude": lon, "hourly": "wind_speed_10m",
                "wind_speed_unit": "mph", "timezone": "UTC", "start_date": d, "end_date": d})["hourly"]
    return j["wind_speed_10m"][j["time"].index(start.strftime("%Y-%m-%dT%H:00"))]


def weather_under(hourly, start):
    """Same test as the backtest: the kickoff hour and the next three."""
    i = hourly["time"].index(start.strftime("%Y-%m-%dT%H:00"))
    wind, rain = hourly["wind_speed_10m"][i:i + 4], hourly["precipitation"][i:i + 4]
    return sum(wind) / 4 >= 10 or sum(rain) >= 1


def forecast(team, start):
    lat, lon = STADIUMS[team]
    return api.get("https://api.open-meteo.com/v1/forecast", {"latitude": lat, "longitude": lon, "hourly": "wind_speed_10m,precipitation",
                   "wind_speed_unit": "mph", "timezone": "UTC", "start_date": start.strftime("%Y-%m-%d"),
                   "end_date": (start + pd.Timedelta(days=1)).strftime("%Y-%m-%d")})["hourly"]


def nfl_picks(now):
    G = games("nfl", r"nfl-[a-z]+-[a-z]+-\d{4}-\d\d-\d\d$", now, 3, 7)
    if not G:
        return []
    sched = pd.read_csv(SCHEDULE)
    ret, edges, out = {}, {}, []
    for e, t, h in G:
        rs = rungs(e)
        away, home = e["slug"].upper().split("-")[1:3]
        day = (t - pd.Timedelta(hours=6)).strftime("%Y-%m-%d")   # US date of a UTC kickoff
        g = sched[(sched.away_team == away) & (sched.home_team == home) & (sched.gameday == day)]
        for r, side in ladder(rs):
            out.append(("nfl_ladder", e, t, h, r, side, None))
        for r in rs:
            if r["kind"] == "spreads" and 0.03 < r["mid"] < 0.2:
                out.append(("nfl_longshot", e, t, h, r, 1, None))
        if g.empty:
            print("no nflverse game for", e["slug"]); continue
        g = g.iloc[0]
        main, total = main_rung(rs, "spreads"), main_rung(rs, "totals")

        def bet_team(rule, where):
            if main:
                out.append((rule, e, t, h, main, 0 if (where == "home") == main["home"] else 1, None))
        dog = lookahead(g, sched)
        if dog:
            bet_team("nfl_lookahead", dog)
        try:
            key = (g.season, g.week)
            if key not in edges:
                edges[key] = special_edges(special_teams(g.season), sched, *key)
            for where, team in (("home", home), ("away", away)):
                if edges[key].get(team, 0) >= SPECIAL_EDGE:
                    bet_team("nfl_special", where)
        except Exception as x:
            print("special teams skipped:", type(x).__name__, x)
        if g.game_type == "REG":
            try:
                key = (g.season, g.week)
                if key not in ret:
                    ids = pd.read_csv(f"{NFLVERSE}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna()
                    sn = pd.concat([pd.read_csv(f"{NFLVERSE}/snap_counts/snap_counts_{y}.csv") for y in (g.season - 1, g.season)])
                    ret[key] = returners(g.season, g.week, pd.read_csv(f"{NFLVERSE}/injuries/injuries_{g.season}.csv"), sn, ids)
                diff = ret[key].get(home, 0) - ret[key].get(away, 0)
                if abs(diff) >= 0.3:
                    bet_team("nfl_returners", "home" if diff > 0 else "away")
            except Exception as x:
                print("returners skipped:", type(x).__name__, x)
        if total and g.roof == "outdoors" and g.location == "Home" and home in STADIUMS:
            try:
                w = wind_mph(home, t)
                print(e["slug"], "forecast wind", w)
                if w >= 15:
                    out.append(("nfl_wind", e, t, h, total, 1, None))
            except Exception as x:
                print("wind skipped:", type(x).__name__, x)
            try:
                if weather_under(forecast(home, t), t):
                    out.append(("nfl_weather", e, t, h, total, 1, None))
            except Exception as x:
                print("weather skipped:", type(x).__name__, x)
    return out


# ---- place, settle, summarize ----------------------------------------------
def us_ask(event_slug, market_slug, outcome):
    if event_slug not in us._us_cache:   # US slugs use the US date, so night games can be a day earlier there
        d = dt.date.fromisoformat(event_slug[-10:]) - dt.timedelta(days=1)
        us._us_cache[event_slug] = us.us_event_for(event_slug) or us.us_event_for(event_slug[:-10] + d.isoformat())
    p = us.us_match(event_slug, market_slug, outcome)[2]
    return float(p) if p and (event_slug, market_slug, outcome) in us._us_pick and 0 < float(p) < 1 else None


def place(pick, now):
    rule, e, t, h, r, side, model_p = pick
    asks, _ = api.book(r["tokens"][side])
    if not asks:
        return None
    ask, shares = asks[0]
    try:
        us = us_ask(e["slug"], r["slug"], r["outs"][side])
    except Exception as x:
        print("US price failed:", type(x).__name__); us = None
    line = r["line"] if side == 0 or r["kind"] == "totals" else -r["line"]
    return {"placed_utc": now.strftime("%Y-%m-%dT%H:%MZ"), "sport": rule[:3], "rule": rule, "event_slug": e["slug"],
            "start_utc": t.strftime("%Y-%m-%dT%H:%MZ"), "hours_out": round(h, 1), "market_id": r["market_id"],
            "pick": f"{r['outs'][side]} {line:{'+' if r['kind'] == 'spreads' else ''}g}", "side": side,
            "model_p": "" if model_p is None else round(model_p, 3), "mid": round(r["mid"] if side == 0 else 1 - r["mid"], 4),
            "book_spread": round(r["book_spread"], 3), "ask": ask, "ask_shares": round(shares, 1),
            "us_ask": us or "", "venue": "us" if us else "intl", "price": us or ask, "last_mid": "", "status": "open", "payout": "", "pnl": ""}


def settle(b, m, now):
    """Update an open bet from its gamma market: the last pre-game mid, then the result once resolved."""
    side = int(b["side"])
    if now < pd.Timestamp(b["start_utc"]):
        if m.get("bestBid") and m.get("bestAsk"):
            mid = (m["bestBid"] + m["bestAsk"]) / 2
            b["last_mid"] = round(mid if side == 0 else 1 - mid, 4)
    elif m.get("closed"):
        pay = float(json.loads(m["outcomePrices"])[side])
        if 0.01 < pay < 0.99 and abs(pay - 0.5) > 1e-6:
            return   # not a final price yet
        p = float(b["price"])
        b["payout"], b["pnl"] = round(pay), round(pay - p - fee(p), 4)
        b["status"] = "won" if pay > 0.99 else "lost" if pay < 0.01 else "void"
        if b["status"] == "void":
            b["payout"] = 0.5


def summarize(bets):
    """Per rule and per sport. cents = profit per $1 contract after fees; move = mid drift toward us before the game."""
    out = []
    groups = [(r, [b for b in bets if b["rule"] == r]) for r in sorted({b["rule"] for b in bets})]
    # win rate only means something near 50c, so the NFL total leaves out the ladder and longshot rules
    groups += [(k + "_bettable", [b for b in bets if b["rule"] == k and b["model_p"] and float(b["model_p"]) > float(b["price"]) + fee(float(b["price"]))]) for k in ("cbb_early", "cbb_early_v3")]
    groups += [("nfl_three_spots", [b for b in bets if b["rule"] in ("nfl_wind", "nfl_returners", "nfl_lookahead")])]
    for name, bs in groups:
        done = [b for b in bs if b["status"] in ("won", "lost")]
        mv = [float(b["last_mid"]) - float(b["mid"]) for b in bs if b["last_mid"] not in ("", None)]
        avg = lambda v: round(sum(v) / len(v), 4) if v else ""
        out.append({"rule": name, "open": sum(b["status"] == "open" for b in bs), "settled": len(done),
                    "games": len({b["event_slug"] for b in done}), "win_rate": avg([b["status"] == "won" for b in done]),
                    "break_even": avg([float(b["price"]) + fee(float(b["price"])) for b in done]),
                    "cents": round(100 * sum(float(b["pnl"]) for b in done) / len(done), 2) if done else "",
                    "move_cents": round(100 * sum(mv) / len(mv), 2) if mv else ""})
    return out


def write(path, rows, fields):
    with open(path + ".tmp", "w", newline="") as f:
        w = csv.DictWriter(f, fields); w.writeheader(); w.writerows(rows)
    os.replace(path + ".tmp", path)


def main():
    now = pd.Timestamp.now(tz="UTC")
    bets = list(csv.DictReader(open(BETS, newline=""))) if os.path.exists(BETS) else []
    cache = {}
    for b in bets:
        if b["status"] != "open":
            continue
        try:
            k = b["market_id"]
            cache[k] = cache.get(k) or api.get(f"{api.GAMMA}/markets/{k}")
            settle(b, cache[k], now)
        except Exception as x:
            print("settle", b["event_slug"], type(x).__name__, x)
    done, new = {(b["rule"], b["event_slug"]) for b in bets}, []
    for find in (cbb_picks, nfl_picks):
        try:
            for pick in find(now):
                if (pick[0], pick[1]["slug"]) not in done:   # each rule bets a game once, in one run
                    row = place(pick, now)
                    if row:
                        new.append(row)
        except Exception as x:   # one sport failing must not stop the other; the job still goes red below
            print(find.__name__, "FAILED", type(x).__name__, x); cache["failed"] = True
    bets += new
    write(BETS, bets, FIELDS)
    summary = summarize(bets)
    write(SUMMARY, summary, list(summary[0]))
    print(f"{len(new)} new bets, {sum(b['status'] == 'open' for b in bets)} open")
    for s in summary:
        print(s)
    if cache.get("failed"):
        sys.exit(1)


if __name__ == "__main__":
    main()
