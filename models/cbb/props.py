"""CBB player props: Action Network's saved lines (free, no key, from Nov 2024), and a model that prices them.
pull(): every player's line and odds at each book, one call per day and stat -> data/cbb/hist_props.csv.gz
project(): expected minutes x per-minute rate for every player before every game, with our own projected score and who he plays
learn(), chance(): 1. a regression per stat turns that into a projection (fit on player games, no betting lines needed)
                   2. chance of the over = the book's own chance + a weight x (projection - line) + how much books lean to the over
Only the "open" line is used to learn and test: whether the consensus and BetMGM records exist depends on how the game went, which fakes an edge.
Usage: python models/cbb/props.py test -> learn on 2023-24 (projection) and 2024-25 (lines), score 2025-26 and 2026-27 (about 1 minute)
       python models/cbb/props.py fit  -> props_weights.json, from every season (never backtest with it)
       python models/cbb/props.py live -> data/cbb/prop_picks.csv: today's and tomorrow's picks, logged once and graded, with the same book's last line
                                           and odds before tip-off (needs model_lines.csv from v4.py lines)"""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import json, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, requests
sys.path.insert(0, "models/cbb")
import v4
STATS = {"points": "27_points", "rebounds": "23_rebounds", "assists": "26_assists", "threes": "21_3fgm", "pra": "85_points_rebounds_assists"}
BOOKS = {15: "consensus", 30: "open", 68: "dk", 69: "fanduel", 71: "rivers", 75: "mgm", 79: "bet365"}
FILE, WEIGHTS, PICKS, MIN_EV = "data/cbb/hist_props.csv.gz", "models/cbb/props_weights.json", "data/cbb/prop_picks.csv", .03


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
    t = d.groupby(["event_id", "team_id", "opp_id", "day"], sort=False)[BASE].sum(min_count=1).reset_index()
    own, k1 = before(t, "team_id", BASE, 15); allow, k2 = before(t, "opp_id", BASE, 15); lg = t[BASE].mean()
    for c in BASE:
        w_old = (old.minutes * .5).clip(upper=250)
        d["r_" + c] = (slow[c] * n2 + old[c] / old.minutes.clip(lower=1) * w_old + lg[c] / 200 * 60) / (slow["min"] * n2 + w_old + 60)
        d["x_" + c] = d.xmin * d["r_" + c]
        t["opp_" + c] = np.log(((allow[c] * k2 + lg[c] * 6) / (k2 + 6)) / lg[c]); t["own_" + c] = (own[c] * k1 + lg[c] * 3) / (k1 + 3)
    d = d.merge(t[["event_id", "team_id"] + [p + c for p in ("opp_", "own_") for c in BASE]], on=["event_id", "team_id"], how="left")
    d["env"] = np.log(d.team_pts / d.own_points)
    return d


def norm(s): return " ".join(w for w in "".join(c if c.isalnum() or c == " " else "" for c in str(s).lower().replace("-", " ")).split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def attach(p, d):
    """Prop lines + the player's row in d (project()), matched on day and name. Names shared by two players that day are dropped."""
    a = d.assign(key=d.name.map(norm), day=d.day.dt.strftime("%Y-%m-%d")); a = a[~a.duplicated(["day", "key"], keep=False)]
    return p.assign(key=p.player.map(norm)).merge(a.drop(columns=["name", "home", "season"], errors="ignore").assign(at_home=a.home), on=["day", "key"], how="inner")


pay = lambda o: np.where(o > 0, o / 100, 100 / -o)      # profit on $1 at American odds
def feats(x, c):
    z = x["x_" + c]
    return np.column_stack([z, z * x.env, z * x["opp_" + c], z * x.blowout / 10, z * x.at_home, x["r_" + c] * 20, x.xstart]).astype(float)


def priced(m, book="open"):
    """Lines of one book with odds on both sides, and the book's own chance of the over."""
    m = m[(m.book == book) & m["stat"].isin(BASE) & m.env.notna() & m.over.between(-250, 250) & m.under.between(-250, 250)].copy()
    a, b = 1 / (1 + pay(m.over)), 1 / (1 + pay(m.under)); m["fair"] = a / (a + b); return m


def add_gap(m, W):
    m["proj"] = np.nan
    for c in BASE: k = m["stat"] == c; m.loc[k, "proj"] = v4.use(feats(m[k], c), W["proj"][c])
    m["gap"] = (m.proj - m.line) / np.sqrt(m.line + .5)      # in units of how much the stat swings
    return m


def learn(d, m):
    """d = project() rows to fit the projection on, m = priced() rows with results (real) to fit the edge on."""
    d = d[(d.n >= 3) & (d.xmin >= 15) & d.env.notna()].assign(at_home=lambda x: x.home)
    W = {"proj": {c: v4.ridge(feats(d, c), d[c].to_numpy(float), 1.0) for c in BASE}, "edge": {}}
    m = add_gap(m[m.real != m.line].copy(), W)
    for c in BASE: q = m[m["stat"] == c]; W["edge"][c] = v4.ridge(q[["gap"]].to_numpy(float), ((q.real > q.line) - q.fair).to_numpy(float), 200.0)
    return W


def chance(m, W):
    """Adds p_over, the side to take, and its expected profit per $1."""
    m = add_gap(m.copy(), W); m["p_over"] = np.nan
    for c in BASE: k = m["stat"] == c; m.loc[k, "p_over"] = (m.fair[k] + v4.use(m.loc[k, ["gap"]].to_numpy(float), W["edge"][c])).clip(.02, .98)
    a, b = m.p_over * (1 + pay(m.over)) - 1, (1 - m.p_over) * (1 + pay(m.under)) - 1
    m["side"], m["ev"] = np.where(a >= b, "over", "under"), np.maximum(a, b); return m


def profit(m):
    """Per $1 on m.side. A push returns the stake."""
    won = np.where(m.side == "over", m.real > m.line, m.real < m.line)
    return np.where(m.real == m.line, 0, np.where(won, np.where(m.side == "over", pay(m.over), pay(m.under)), -1))


def history(seasons, weights):
    """project() for past seasons, with v4's lines as they'd have been before each game."""
    g = v4.all_features(*v4.setup(seasons=list(seasons)), seasons=list(seasons)); g["margin"], g["total"] = v4.price(g, weights); g = g.set_index("event_id")
    p = pd.read_csv("data/cbb/hist_player_seasons.csv.gz")
    return pd.concat([project(logs(s), p[p.season == s - 1], g).assign(season=s) for s in seasons], ignore_index=True)


def results(m):
    m["real"] = np.select([m["stat"] == c for c in BASE], [m[c] for c in BASE], np.nan); return m


def live(days=2):
    """Picks at each player's best price among the books that have him. Only games v4 has a line for."""
    now = pd.Timestamp.now(tz="UTC"); today = (now - pd.Timedelta(hours=10)).tz_localize(None).floor("D")
    now_lines = pd.DataFrame(); got = [x for x in (day_lines(today + pd.Timedelta(days=i), c) for i in range(days) for c in BASE) if x is not None]
    g = pd.read_csv("data/cbb/model_lines.csv"); g["tip"] = pd.to_datetime(g.date, utc=True); g = g[g.tip > now]
    d, e = logs(v4.LIVE), pd.read_csv(f"data/cbb/espn_games_{v4.LIVE}.csv.gz").drop_duplicates("event_id").set_index("event_id"); new = pd.DataFrame()
    if got and len(g):
        ids = {s: g.event_id.map(e[s + "_id"]) for s in v4.SIDES}
        up = pd.concat([pd.DataFrame({"event_id": g.event_id, "team_id": ids[s], "opp_id": ids[o], "home": float(s == "home"), "day": (g.tip - pd.Timedelta(hours=10)).dt.tz_localize(None).dt.floor("D")})
                        for s, o in (("home", "away"), ("away", "home"))]).dropna(subset=["team_id", "opp_id"])
        up = up.sort_values("day").drop_duplicates("team_id")      # each team's next game
        up = up.merge(d.drop_duplicates("athlete_id", keep="last")[["team_id", "athlete_id", "name"]], on="team_id")
        hist = pd.read_csv("data/cbb/hist_player_seasons.csv.gz")
        x = project(pd.concat([d, up], ignore_index=True), hist[hist.season == v4.LIVE - 1], g.assign(margin=g.margin_exact, total=g.total_exact).set_index("event_id"))
        m = attach(pd.concat(got), x[x["min"].isna()]); W = json.load(open(WEIGHTS))
        m = pd.concat([priced(m, b) for b in BOOKS.values() if b not in ("consensus", "open")])
        now_lines = m
        if len(m):
            m = chance(m, W).sort_values("ev", ascending=False).drop_duplicates(["event_id", "athlete_id", "stat"]); print(len(m), "player lines priced")
            m["odds"] = np.where(m.side == "over", m.over, m.under); m["chance"] = np.where(m.side == "over", m.p_over, 1 - m.p_over)
            new = m[m.ev > MIN_EV][["day", "event_id", "athlete_id", "player", "stat", "side", "line", "odds", "book", "proj", "chance", "ev"]].round({"proj": 1, "chance": 3, "ev": 3})
    old = pd.read_csv(PICKS) if os.path.exists(PICKS) else new.iloc[:0]
    k = pd.concat([x for x in (old, new) if len(x)]) if len(old) or len(new) else new
    if k.empty: return print("no prop picks")
    k = grade(k.drop_duplicates(["event_id", "athlete_id", "stat"]).reset_index(drop=True), d); k = last_price(k, now_lines, f"{now:%Y-%m-%dT%H:%MZ}"); k.to_csv(PICKS, index=False)
    z = k[k.result.isin(["win", "loss"])]; print(f"{len(new)} picks now, {len(k)} logged, graded {(z.result == 'win').sum()}-{(z.result == 'loss').sum()}")


def last_price(k, m, now):
    """The picked book's newest line and our side's odds. m only holds games that haven't started, so the last one kept is the closing price."""
    k = k.copy()
    for c, t in (("last_line", float), ("last_odds", float), ("last_utc", object)): k[c] = k[c].astype(t) if c in k else pd.Series(np.nan, k.index, dtype=t)
    if not len(m): return k
    key = ["event_id", "athlete_id", "stat", "book"]; x = m.drop_duplicates(key).set_index(key).reindex(pd.MultiIndex.from_frame(k[key])); f = x.line.notna().to_numpy()
    k.loc[f, "last_line"] = x.line.to_numpy()[f]; k.loc[f, "last_odds"] = np.where(k.side == "over", x.over, x.under)[f]; k.loc[f, "last_utc"] = now; return k


def grade(k, d):
    """win, loss, push, or void when his team's box score is in and he didn't play. Blank = not played yet."""
    real = d.set_index(["event_id", "athlete_id"])[BASE].stack()
    k["real"] = real.reindex(pd.MultiIndex.from_frame(k[["event_id", "athlete_id", "stat"]])).to_numpy()
    x = (k.real - k.line) * np.where(k.side == "over", 1, -1)
    k["result"] = np.select([x > 0, x < 0, x == 0, k.event_id.isin(d.event_id)], ["win", "loss", "push", "void"], ""); return k


if __name__ == "__main__" and "live" in sys.argv: live()
if __name__ == "__main__" and ("test" in sys.argv or "fit" in sys.argv):
    g = v4.all_features(*v4.setup(seasons=v4.EVEN, pre_years=v4.EVEN), seasons=v4.EVEN)
    d = history([2024, 2025, 2026, 2027], v4.learn(g)); p = pd.read_csv(FILE)
    lines = lambda s, book="open": results(priced(attach(p[p.season == s], d[d.season == s]), book))
    if "fit" in sys.argv:
        json.dump(learn(d, pd.concat([lines(s) for s in (2025, 2026, 2027)])), open(WEIGHTS, "w"), indent=1); print("saved", WEIGHTS); sys.exit()
    W = learn(d[d.season == 2024], lines(2025))
    for s in (2026, 2027):
        for book in ("open", "bet365"):
            m = chance(lines(s, book), W); m["roi"] = profit(m)
            for e in ((.03, .06, .1) if book == "open" else (.03,)):
                k = m[(m.ev > e) & (m.real != m.line)]; t = k.groupby("day").roi.agg(["sum", "size"]); r = t["sum"].sum() / t["size"].sum()
                print(s, f"{book:6s} EV over {e:.0%}: {len(k)} picks, right {(k.roi > 0).mean() * 100:.1f}%, ROI {r * 100:.1f}% +- {np.sqrt(((t['sum'] - r * t['size']) ** 2).sum()) / t['size'].sum() * 100:.1f}, unders {(k.side == 'under').mean() * 100:.0f}%",
                      {c: (len(q), f"{q.roi.mean() * 100:.1f}%") for c, q in k.groupby("stat")} if e == .03 else "")
