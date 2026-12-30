"""CBB v4: makes a spread, total and moneyline for every D1 game, fit to land on the closing line (far less noisy than final scores).
1. preseason(): team ratings before game one, from the last three seasons, players lost and transferred in, and the conference. Fit on 2010-23.
2. rate(): offense and defense ratings refit every day on scores, on past closing lines, and on where closing lines disagree with the scores rating.
3. features(): those ratings, how lines and results have moved for each team lately, who played last time, home edge by team.
4. learn(): one regression puts the line where the closing line should be, a second one nudges it toward how games really end (NUDGE, 7-8 inputs each).
   That is where it disagrees with the book on purpose. Weights: v4_weights.json (python models/cbb/v4.py fit).
Usage: python models/cbb/v4.py         -> backtest: learn on even seasons 2010-20, score odd seasons 2011-21, then 2009, 2022 and 2024-27 (about 1 minute)
       python models/cbb/v4.py walk    -> best picks (60%+ chance at the opener), each season learned from earlier seasons only
       python models/cbb/v4.py fit     -> refit the weights on every season with lines
       python models/cbb/v4.py lines   -> data/cbb/model_lines.csv, the lines for the next 3 days (needs ESPN; predict.py runs it daily),
                                            and data/cbb/model_picks.csv, every game where we were VALUE+ points off the book, graded
Only closing lines of finished games are used, never the line of the game being priced."""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")   # seasons run side by side instead
import datetime as dt, functools, json, sys, warnings
from concurrent.futures import ProcessPoolExecutor
from math import erf
import numpy as np, pandas as pd
sys.path.insert(0, "models/cbb")
import pull, ratings as R, v3
warnings.filterwarnings("ignore", category=pd.errors.DtypeWarning)
SIDES, FIRST, LIVE = ("home", "away"), 2024, 2027      # FIRST = first season with a full set of saved lines
RATINGS = ["pre", "res", "mk"]                        # each also gets a weight that fades as the season goes on; md is the main one
COLS = ["md", *RATINGS, "home", *(f"{k}{n}" for k in ("gap", "beat") for n in (1, 3, 8)), "line", "edge", "conf", "luck", "two"]
NUDGE = {"m": ["size", "pre", "edge", "luck", "total", "b2b", "ast", "tz"], "t": ["size", "pre", "luck", "two", "line", "home", "week"]}   # what closing lines get slightly wrong
WEIGHTS, PICKS, VALUE = "models/cbb/v4_weights.json", "data/cbb/model_picks.csv", 1.5
TYPO, SURE = {"m": 8, "t": 15}, .60      # further off the book than this is a bad line, not value; a "best" pick is this likely to win at the opener
EVEN, ODD, NEW, RECENT = range(2010, 2021, 2), range(2011, 2022, 2), (2009, 2022), range(FIRST, LIVE + 1)     # seasons with lines: train, test, second test, already used by older models
ALL = [*EVEN, *ODD, *NEW, *RECENT]


def rate(g, y, prior, mu, lam, half_life, hca=0.0, hca_pen=50.0):
    """Ridge offense/defense ratings refit every day, on earlier days only. y: games x (home, away) x stats, blank = predict but don't learn.
    prior: {team: 2 x stats}. Returns expected y for each game, and the ratings after the last day."""
    teams = pd.Index(sorted(set(g.home_id) | set(g.away_id) | set(prior))); n, m, s = len(teams), len(g), y.shape[2]
    hi, ai, r = teams.get_indexer(g.home_id), teams.get_indexer(g.away_id), np.arange(m)
    X = np.zeros((2, m, 2 * n + 2))
    X[0, r, hi] = X[1, r, ai] = 1; X[0, r, n + ai] = X[1, r, n + hi] = -1; X[:, :, 2 * n] = 1
    X[0, :, 2 * n + 1] = ~g.neutral.to_numpy(bool) * .5; X[1, :, 2 * n + 1] = -X[0, :, 2 * n + 1]
    pen, pr = np.full(2 * n + 2, float(lam)), np.zeros((2 * n + 2, s))
    pen[2 * n:], pr[2 * n], pr[2 * n + 1] = (5.0, hca_pen), mu, hca
    for t, v in prior.items():
        k = teams.get_loc(t); pr[[k, n + k]] = v
    A, b, out, known = np.zeros((2 * n + 2,) * 2), np.zeros(pr.shape), np.empty((2, m, s)), np.isfinite(y).all(axis=(1, 2))
    day, f, last = (g.day - g.day.min()).dt.days.to_numpy(), .5 ** (1 / half_life), -1
    for t in [*np.unique(day), day.max() + 1]:
        k = (day == last) & known
        for i in (0, 1): A += X[i, k].T @ X[i, k]; b += X[i, k].T @ y[k, i]
        A *= f ** (t - last); b *= f ** (t - last); last = t
        beta, k = np.linalg.solve(A + np.diag(pen), b + pen[:, None] * pr), day == t
        out[:, k] = X[:, k] @ beta
    return out.transpose(1, 0, 2), {t: beta[[k, n + k]] for k, t in enumerate(teams)}


@functools.lru_cache(40)
def load(season):
    """Finished D1 games. Seasons before 2019 come from the history table."""
    if season >= 2019: return R.load(season)
    g = pd.read_csv("data/cbb/hist_games.csv.gz", low_memory=False)
    g = g[(g.season == season) & (g.status_type_name == "STATUS_FINAL")].dropna(subset=["home_score", "away_score"]).rename(
        columns={"game_id": "event_id", "neutral_site": "neutral", "home_location": "home", "away_location": "away"})
    n = pd.concat([g.home_id, g.away_id]).value_counts(); ok = set(n[n >= 10].index)
    g = g[g.home_id.isin(ok) & g.away_id.isin(ok)].astype({"home_id": int, "away_id": int})
    g["date"] = pd.to_datetime(g.date, utc=True); g["neutral"] = g.neutral.astype(str).eq("True")
    return g.assign(day=(g.date - pd.Timedelta(hours=10)).dt.floor("D")).sort_values("date").reset_index(drop=True)


def book_lines(season):
    """Opening and closing lines by game."""
    d = pd.read_csv("data/cbb/hist_lines.csv.gz").query("season == @season") if season < FIRST else pd.read_csv(f"data/cbb/lines_{season}.csv.gz")
    return d.drop_duplicates("event_id").set_index("event_id")


def points(g): return g[["home_score", "away_score"]].to_numpy(float)[:, :, None]


# ---- 1. preseason
PRE = ["own1", "own2", "own3", "conf", "lost", "tin", "back"]
def player_values(p, end):
    """v3's box score value, plus the player's share of how good his team was (a starter on a top team is worth more than his box score says)."""
    v = v3.player_values(p)
    share = p.minutes / p.groupby("team_id").minutes.transform("sum")
    net = p.team_id.map({t: x[0] + x[1] for t, x in end.items()}).fillna(-15)
    return v.assign(adj=v.val + share * net, share=share)


def pre_inputs(ends, last, now, conf):
    """One row per (team, side): what is known before the season. ends = final ratings of the last three seasons, newest first."""
    v = player_values(last, ends[0]); key = lambda d: pd.MultiIndex.from_frame(d[["team_id", "athlete_id"]])
    here = key(v).isin(key(now))
    m = now[["team_id", "athlete_id"]].merge(v.rename(columns={"team_id": "old"}), on="athlete_id")
    teams, rows = pd.Index(list(conf)), []
    mv = pd.DataFrame({"lost": v[~here].groupby("team_id").adj.sum(), "tin": m[m.old != m.team_id].groupby("team_id").adj.sum(),
                       "back": v[here].groupby("team_id").share.sum()}).reindex(teams)
    seen = teams.isin(now.team_id) & teams.isin(last.team_id)       # roster unknown = average turnover
    mv[seen] = mv[seen].fillna(0); mv[~seen] = np.nan; mv = (mv - mv.mean()).fillna(0)
    c = pd.Series(teams.map(conf), teams)
    for side in (0, 1):
        d = mv.copy()
        for i, e in enumerate(ends): d[f"own{i + 1}"] = [e[t][side] if t in e else np.nan for t in teams]
        d["own1"] = d.own1.fillna(d.own1.groupby(c).transform("mean")).fillna(-5)
        d["own2"] = d.own2.fillna(d.own1); d["own3"] = d.own3.fillna(d.own2)
        d["conf"] = d.own1.groupby(c).transform("mean").fillna(-5)
        rows.append(d.assign(side=side))
    return pd.concat(rows)


def hist_ends(tab, last=2023):
    """Season-end ratings from 2006 on, from scores alone (no neutral courts are marked before 2008)."""
    out = {}
    for s in range(2006, last + 1):
        g = tab["games"]; g = g[(g.season == s) & (g.status_type_name == "STATUS_FINAL")].dropna(subset=["home_score", "away_score"])
        n = pd.concat([g.home_id, g.away_id]).value_counts(); d1 = set(n[n >= 10].index)
        g = g[g.home_id.isin(d1) & g.away_id.isin(d1)]
        g = g.assign(neutral=g.neutral_site.astype(str).eq("True"), day=pd.Timestamp("2000-01-01"))   # one refit, all games equal
        mu = points(g).mean()
        out[s] = rate(g, points(g), {}, mu, 1.0, 1e6, hca=3.0)[1]
        out[s] = {t: x[:, 0] for t, x in out[s].items()}
    return out


def pre_fit(tab, ends, years=range(2010, 2024)):
    """Preseason weights: next season's final ratings on what was known before it."""
    at, W = lambda n, s: tab[n][tab[n].season == s], {}
    d = pd.concat([pre_inputs([ends[s - 1], ends[s - 2], ends[s - 3]], at("player_seasons", s - 1), roster(at("player_seasons", s), s), v3.conferences(at("games", s)))
                   .assign(y=lambda x: [ends[s].get(t, (np.nan,) * 2)[k] for t, k in zip(x.index, x.side)]) for s in years]).dropna(subset=["y"])
    for side in (0, 1):
        x = d[d.side == side]; X = np.c_[x[PRE], np.ones(len(x))]
        W[side] = np.linalg.lstsq(X, x.y.to_numpy(float), rcond=None)[0]
    return W


def preseason(ends, last, now, conf, W):
    d = pre_inputs(ends, last, now, conf); out = {}
    for side in (0, 1):
        x = d[d.side == side]; p = np.c_[x[PRE], np.ones(len(x))] @ W[side]
        out[side] = dict(zip(x.index, p - p.mean()))
    return {t: np.array([[out[0][t]], [out[1][t]]]) for t in out[0]}


def home_edges(tab, ends, season):
    """How many points better than average each team does at home, last 10 seasons before `season`, shrunk (altitude, travel, crowd)."""
    rows = []
    for s in range(max(2008, season - 10), min(season, 2024)):
        g = tab["games"]; g = g[(g.season == s) & (g.status_type_name == "STATUS_FINAL") & ~g.neutral_site.astype(str).eq("True") & g.home_id.isin(ends[s]) & g.away_id.isin(ends[s])]
        net = {t: x.sum() for t, x in ends[s].items()}
        e = (g.home_score - g.away_score) - g.home_id.map(net) + g.away_id.map(net); e -= e.mean()
        rows += [pd.DataFrame({"t": g.home_id, "h": e}), pd.DataFrame({"t": g.away_id, "a": -e})]
    q = pd.concat(rows).groupby("t").agg(h=("h", "mean"), a=("a", "mean"), n=("h", "count"))
    return ((q.h - q.a) / 2 * q.n / (q.n + 60)).dropna().to_dict()      # half the home-away gap = edge at home above average


# ---- 3. features
def game_score(d): return (d.points + .4 * d.fgm - .7 * d.fga - .4 * (d.fta - d.ftm) + .7 * d.oreb + .3 * d.dreb + d.stl + .7 * d.ast + .7 * d.blk - .4 * d.pf - d.tov)
def player_games(season):
    """Minutes and Game Score of every player who played, by game."""
    b = pd.read_csv(f"data/cbb/box_{season}.csv.gz")
    b = b[pd.to_numeric(b.MIN, errors="coerce") > 0]
    made = lambda c: b[c].astype(str).str.split("-", expand=True).reindex(columns=[0, 1])
    d = b.rename(columns=dict(PTS="points", OREB="oreb", DREB="dreb", STL="stl", AST="ast", BLK="blk", PF="pf", TO="tov", MIN="min"))
    d[["fgm", "fga"]], d[["ftm", "fta"]] = made("FG"), made("FT")
    c = ["points", "fgm", "fga", "ftm", "fta", "oreb", "dreb", "stl", "ast", "blk", "pf", "tov", "min"]
    d[c] = d[c].apply(pd.to_numeric, errors="coerce").fillna(0)
    return d.assign(gs=game_score(d))[["event_id", "team_id", "athlete_id", "min", "gs"]]


def first_games(b, day):
    """In which of his team's games each player first appeared (1 = opener). b: event_id, team_id, athlete_id of everyone who played. day: {event_id: day}."""
    b = b.assign(day=b.event_id.map(day)).dropna(subset=["day"])
    n = b.drop_duplicates(["team_id", "event_id"]).sort_values(["day", "event_id"]); n["first"] = n.groupby("team_id").cumcount() + 1
    return b.merge(n[["team_id", "event_id", "first"]], on=["team_id", "event_id"]).groupby(["team_id", "athlete_id"])["first"].min().reset_index()


def roster(now, season):
    """Players who appeared in their team's first 5 games. Counting anyone who plays later would tell November who is out for the year.
    Teams that haven't played keep the names they have (ESPN's list, see v3.add_rosters)."""
    if season < FIRST: f = pd.read_csv("data/cbb/hist_first.csv.gz").query("season == @season")
    else: f = first_games(player_games(season), load(season).set_index("event_id").day)
    m = now[["team_id", "athlete_id"]].merge(f, on=["team_id", "athlete_id"], how="left")["first"].to_numpy()
    return now[(m <= 5) | ~now.team_id.isin(f.team_id).to_numpy()]


def lineup(g, b, last):
    """Before each game: how good the players who appeared last time are, against the lineups its rating was built on (points per game).
    Below zero = someone who usually plays sat out last time; above = someone is back. b = player_games()."""
    lg = game_score(last)
    avg = lg.sum() / last.minutes.sum()
    old = pd.DataFrame({"gs": .5 * lg, "min": .5 * last.minutes}).groupby(last.athlete_id).sum()      # last season counts half
    out = {s: np.zeros(len(g)) for s in SIDES}
    sched = pd.concat([pd.DataFrame({"t": g[s + "_id"], "ev": g.event_id, "day": g.day, "s": s, "i": np.arange(len(g))}) for s in SIDES]).sort_values("day", kind="stable")
    by = {t: x for t, x in b.groupby("team_id")}
    for t, games in sched.groupby("t"):
        if t not in by: continue
        x = by[t]; M, G = (x.pivot_table(index="event_id", columns="athlete_id", values=c, aggfunc="sum", fill_value=0) for c in ("min", "gs"))
        games = games.assign(k=games.ev.isin(M.index)); played = games[games.k]
        M, G = M.reindex(played.ev).to_numpy(float), G.reindex(played.ev).to_numpy(float)
        o = old.reindex(x.athlete_id.drop_duplicates().sort_values()).fillna(0).to_numpy()
        for s, i, d in zip(games.s, games.i, games.day):
            n = int((played.day < d).sum())
            if n < 2: continue
            m = M[:n]; rate_ = (G[:n].sum(0) + o[:, 0] + 100 * .7 * avg) / (m.sum(0) + o[:, 1] + 100)
            usual = m.sum(0) / np.maximum((m > 0).sum(0), 1) * ((m > 0).mean(0) > .15) * (m[-1] > 0)
            past = m @ rate_ / m.sum(1); w = .5 ** (np.arange(n)[::-1] / 15)
            if usual.sum() > 0: out[s][i] = 200 * (usual @ rate_ / usual.sum() - (w * past).sum() / w.sum())
    return out


def games_before(g):
    """Games already played this season by the less experienced of the two teams."""
    x = pd.concat([pd.DataFrame({"t": g[s + "_id"], "i": np.arange(len(g))}) for s in SIDES]).sort_values("i", kind="stable")
    return x.assign(n=x.groupby("t").cumcount()).groupby("i").n.min().to_numpy()


def played_yesterday(g, side):
    days = pd.concat([pd.DataFrame({"t": g[s + "_id"], "day": g.day}) for s in SIDES]).assign(day=lambda x: x.day + pd.Timedelta(days=1), y=1.0).drop_duplicates()
    return g[["day"]].assign(t=g[side + "_id"]).merge(days, on=["t", "day"], how="left").y.fillna(0).to_numpy()


ZONE = {s: z for z, names in enumerate(("CT DE FL GA IN KY ME MD MA MI NH NJ NY NC OH PA RI SC VT VA WV DC", "AL AR IL IA KS LA MN MS MO NE ND OK SD TN TX WI",
                                        "AZ CO ID MT NM UT WY", "CA NV OR WA", "AK", "HI")) for s in names.split()}
def time_zones(g, games):
    """Time zones the away team crossed minus those the home team crossed (neutral courts). Unknown = 0."""
    games = games.dropna(subset=["venue_address_state"]); at_home = games[games.neutral_site.astype(str) != "True"]
    zone = at_home.assign(z=at_home.venue_address_state.map(ZONE)).groupby("home_id").z.median()
    here = g.event_id.map(games.drop_duplicates("game_id").set_index("game_id").venue_address_state.map(ZONE))
    trip = {s: (here - g[s + "_id"].map(zone)).abs().fillna(0) for s in SIDES}
    return (trip["away"] - trip["home"]).to_numpy()


def features(season, tab, ends, W, up=None):
    """Everything known before each game of a season (plus the unplayed games in `up`), and its closing line."""
    at = lambda n, s: tab[n][tab[n].season == s]
    raw, box, ok = load(season), at("team_box", season), d1(season)
    raw = raw[raw.home_id.isin(ok) & raw.away_id.isin(ok)].reset_index(drop=True)
    g = v3.deluck(raw, box)
    if up is not None: g = pd.concat([g, up.assign(home_score=np.nan, away_score=np.nan)], ignore_index=True)
    g["day"] = (pd.to_datetime(g.date, utc=True) - pd.Timedelta(hours=10)).dt.floor("D").dt.tz_localize(None)
    g = g.sort_values("day", kind="stable").reset_index(drop=True); g["neutral"] = g.neutral.astype(bool)
    l = book_lines(season)
    cm, ct = -g.event_id.map(l.close_spread), g.event_id.map(l.close_total)
    played = g.home_score.notna(); cm, ct = cm.where(played), ct.where(played)   # an unplayed game's line is never an input
    conf = v3.conferences(at("games", season))
    pr = preseason([ends[season - 1], ends[season - 2], ends[season - 3]], at("player_seasons", season - 1), roster(at("player_seasons", season), season), conf, W)
    d = g[["event_id", "day", "date", "home", "away", "home_id", "away_id", "neutral"]].assign(season=season, close_m=cm, close_t=ct)
    def add(name, o): d[name + "_m"], d[name + "_t"] = o[:, 0, 0] - o[:, 1, 0], o[:, 0, 0] + o[:, 1, 0]
    mu = points(load(season - 1)).mean()
    y, lines = points(g), np.stack([(ct + cm) / 2, (ct - cm) / 2], 1)[:, :, None]      # each team's points, by result and as the line implied
    add("pre", rate(g.assign(day=g.day.min()), y * np.nan, pr, mu, 1.0, 100.0, 3.0)[0])
    res = rate(g, y, pr, mu, 5.0, 150.0, 3.0)[0]; add("res", res)
    add("mk", rate(g, lines, pr, mu, .3, 30.0, 3.0)[0])
    add("md", res + rate(g, lines - res, {}, 0.0, .3, 15.0)[0])     # scores rating + how far the market has disagreed with it
    b = box.drop_duplicates(["game_id", "team_id"]).set_index(["game_id", "team_id"]); luck = {}
    over = lambda made, tried: made - made.sum() / tried.sum() * tried      # points above what an average shooter makes on the same shots
    for n, x in dict(luck=over(3 * b.fg3m, b.fg3a), two=over(2 * (b.fgm - b.fg3m), b.fga - b.fg3a), ast=b.ast).items():
        luck[n] = {s: x.reindex(pd.MultiIndex.from_arrays([g.event_id, g[s + "_id"]])).set_axis(g.index) for s in SIDES}
    for a, close, sign in (("m", cm, -1), ("t", ct, 1)):            # gap = close vs md, beat = result vs close, in each team's last n games
        final = g.home_score + sign * g.away_score
        for n, x in luck.items(): d[f"{n}_{a}"] = v3.form(d, x["home"] + sign * x["away"], 12, sign)
        for n in (1, 3, 8):
            d[f"gap{n}_{a}"] = v3.form(d, close - d["md_" + a], n, sign)
            d[f"beat{n}_{a}"] = v3.form(d, (final - close).clip(-25, 25), n, sign)
    if season < FIRST: x = pd.read_csv("data/cbb/hist_lineup.csv.gz").set_index("event_id"); L = {s: g.event_id.map(x[s]).fillna(0).to_numpy() for s in SIDES}
    else: L = lineup(g, player_games(season), at("player_seasons", season - 1))
    home = ~g.neutral
    edge = [g[s + "_id"].map(tab["edges"][season]).fillna(0) for s in SIDES]
    d["line_m"], d["line_t"] = L["home"] - L["away"], L["home"] + L["away"]
    d["edge_m"], d["edge_t"] = (edge[0] + edge[1]) * home, (edge[0] - edge[1]) * home
    d["home_m"] = d["home_t"] = home.astype(float)
    d["conf_m"] = d["conf_t"] = (g.home_id.map(conf) == g.away_id.map(conf)).astype(float)
    d["tz_m"], d["week_t"] = time_zones(g, tab["games"]), (g.day - g.day.min()).dt.days / 7
    d["b2b"] = played_yesterday(g, "home") - played_yesterday(g, "away")
    return d.assign(games=games_before(g))


def d1(season):
    """Division 1 teams: everyone in last season's games, plus this season's newcomers. R.load alone lets in small schools early in a season."""
    ids = lambda g: pd.concat([g.home_id, g.away_id])
    n = ids(load(season)).value_counts()
    return set(ids(load(season - 1))) | set(n[n >= 9].index)


def setup(live=None, seasons=range(FIRST, LIVE + 1), pre_years=range(2010, 2024)):
    tab = v3.tables(live)
    ends = hist_ends(tab); W = pre_fit(tab, ends, pre_years)
    for s in range(FIRST, LIVE):
        g = v3.deluck(load(s), tab["team_box"][tab["team_box"].season == s]).assign(day=pd.Timestamp("2000-01-01"))
        ends[s] = {t: x[:, 0] for t, x in rate(g, points(g), {}, points(g).mean(), 1.0, 1e6, hca=3.0)[1].items()}
    tab["edges"] = {s: home_edges(tab, ends, s) for s in seasons}
    return tab, ends, W


def slim(tab, s): return {k: (v if k == "edges" else v[v.season.isin([s, s - 1])]) for k, v in tab.items()}
def all_features(tab, ends, W, seasons=range(FIRST, LIVE + 1)):
    with ProcessPoolExecutor(4) as ex:
        return pd.concat([f.result() for f in [ex.submit(features, s, slim(tab, s), ends, W) for s in seasons]], ignore_index=True)


# ---- 4. the line
def design(d, a):
    X, early = d[[f"{c}_{a}" for c in COLS]].to_numpy(float), np.exp(-d.games.to_numpy(float) / 6)
    E = np.c_[X[:, 1:len(RATINGS) + 1] - X[:, :1], X[:, len(RATINGS) + 1]]
    return np.c_[X, E * early[:, None], early]


def nudges(d, a, close, total):
    """The second regression's inputs. close = the first regression's line, total = its total."""
    x = dict(size=close, pre=d["pre_" + a] - close, total=total, b2b=d.b2b)
    return np.column_stack([x[c] if c in x else d[f"{c}_{a}"] for c in NUDGE[a]]).astype(float)


def ridge(X, y, lam, clip=None):
    """[intercept, weights]. clip: misses beyond it count less, so odd or stale lines don't steer the fit."""
    m, sd, w = X.mean(0), X.std(0) + 1e-9, np.ones(len(y)); Z = np.c_[np.ones(len(y)), (X - m) / sd]
    pen = np.eye(Z.shape[1]) * lam; pen[0, 0] = 0
    for _ in range(10 if clip else 1):
        k = np.linalg.solve((Z * w[:, None]).T @ Z + pen, (Z * w[:, None]).T @ y)
        if clip: w = np.minimum(1, clip / np.maximum(abs(y - Z @ k), 1e-6))
    return [float(k[0] - m / sd @ k[1:]), *map(float, k[1:] / sd)]


use = lambda X, w: w[0] + X @ np.array(w[1:])
def learn(d):
    """Weights for the margin (m) and total (t), from games that had a closing line."""
    W, real = {}, dict(zip("mt", finals(d)))
    for a in "mt":
        ok = d["close_" + a].notna().to_numpy(); W[a] = ridge(design(d, a)[ok], d["close_" + a].to_numpy(float)[ok], 1.0, 1.5)
    first = {a: use(design(d, a), W[a]) for a in "mt"}
    for a in "mt":
        miss = np.clip(real[a].to_numpy(float) - first[a], -30, 30); ok = (d["close_" + a].notna() & np.isfinite(miss)).to_numpy()
        W["nudge_" + a] = ridge(nudges(d, a, first[a], first["t"])[ok], miss[ok], 1000.0)
    return W


def price(d, W, nudge=True):
    """Margin and total for each game. nudge=False: only where the closing line should land."""
    first = {a: use(design(d, a), W[a]) for a in "mt"}
    return [first[a] + nudge * use(nudges(d, a, first[a], first["t"]), W["nudge_" + a]) for a in "mt"]


def sure_inputs(d, W, a):
    """How far we are from the opener: the line we expect it to move to, our nudge on top, and how early and lopsided the game is.
    Each input flips sign with the side, so neither side is favored. Blank when we're so far off that the line is probably a typo."""
    o = d["open_" + a].to_numpy(float); first, ours = (price(d, W, n)["mt".index(a)] - o for n in (False, True))
    ours = np.where(abs(ours) <= TYPO[a], ours, np.nan)
    return np.c_[first, ours - first, ours * np.exp(-d.games.to_numpy(float) / 6), ours * (abs(o) / 10 if a == "m" else (o - 140) / 10)]


def logit(X, y, lam=30.0):
    """Chance of the home side or the over, with no intercept."""
    sd = X.std(0) + 1e-9; Z, w = X / sd, np.zeros(X.shape[1])
    for _ in range(12):
        q = 1 / (1 + np.exp(-Z @ w)); w -= np.linalg.solve((Z * (q * (1 - q))[:, None]).T @ Z + lam * np.eye(len(w)), Z.T @ (q - y) + lam * w)
    return [*map(float, w / sd)]


def chance(d, W, a): return 1 / (1 + np.exp(-sure_inputs(d, W, a) @ np.array(W["sure_" + a])))
def learn_sure(d):
    """Weights for the chance of winning at the opener. Each season is priced with weights from the others, so our lines aren't flattered."""
    S = sorted(d.season.unique()); one = {s: learn(d[d.season != s]) for s in S}; out = {}
    for a in "mt":
        X = np.concatenate([sure_inputs(d[d.season == s], one[s], a) for s in S]); q = pd.concat([d[d.season == s] for s in S]); r = (q["real_" + a] - q["open_" + a]).to_numpy(float)
        ok = np.isfinite(X).all(1) & np.isfinite(r) & (r != 0) & q["close_" + a].notna().to_numpy(); out["sure_" + a] = logit(X[ok], (r > 0)[ok].astype(float))
    return out


def walk(d, s):
    """Best picks in season s, learned from earlier seasons only."""
    t, x, out = d[d.season < s], d[d.season == s], []
    W = learn(t); W.update(learn_sure(t))
    for a in "mt":
        p, r = chance(x, W, a) - .5, x["real_" + a] - x["open_" + a]
        out.append(pd.DataFrame({"season": s, "market": a, "chance": abs(p) + .5, "won": np.sign(p) == np.sign(r)})[(abs(p) >= SURE - .5) & r.notna() & (r != 0)])
    return pd.concat(out)


def add_opens(d):
    l = pd.concat([book_lines(s) for s in d.season.unique()]); m, t = finals(d)
    return d.assign(open_m=-d.event_id.map(l.open_spread), open_t=d.event_id.map(l.open_total), real_m=m, real_t=t)


def finals(d):
    r = pd.concat([load(s) for s in d.season.unique()]).drop_duplicates("event_id").set_index("event_id")
    return d.event_id.map(r.home_score - r.away_score), d.event_id.map(r.home_score + r.away_score)


def spreads(d):
    """How far final scores land from the line (standard deviation), for win and cover chances."""
    ok = d.close_m.notna()
    return [float(np.nanstd((f - p)[ok])) for f, p in zip(finals(d), (d.margin, d.total))]


def home_line(details, home, away):
    """ESPN's "DUKE -5.5" as the home team's spread."""
    t, _, x = str(details or "").strip().rpartition(" ")
    if x.upper() == "EVEN": return 0.0
    try: x = float(x)
    except ValueError: return np.nan
    return x if t == home else -x if t == away else np.nan


def log_picks(out):
    """Adds new picks at the book line we saw first (never changed after that) and grades finished ones."""
    new = [(r.event_id, r.date, r.home, r.away, m, (("home", "away") if m == "spread" else ("over", "under"))[int(v < 0)], line, ours, abs(v), p)
           for r in out.itertuples() for m, v, line, ours, p in (("spread", r.value, r.book_spread, r.home_spread, r.chance), ("total", r.total_value, r.book_total, r.total, r.total_chance)) if abs(v) >= VALUE]
    d = pd.DataFrame(new, columns=["event_id", "date", "home", "away", "market", "side", "book", "ours", "value", "chance"])
    if os.path.exists(PICKS): d = pd.concat([pd.read_csv(PICKS), d])
    d = d.drop_duplicates(["event_id", "market"]).reset_index(drop=True)
    g, c = load(LIVE).drop_duplicates("event_id").set_index("event_id"), book_lines(LIVE); sp = d.market.eq("spread")
    d["close"] = d.event_id.map(c.close_spread).where(sp, d.event_id.map(c.close_total)).where(d.event_id.isin(g.index))
    x = d.event_id.map(g.home_score - g.away_score).add(d.book).where(sp, d.event_id.map(g.home_score + g.away_score) - d.book) * np.where(d.side.isin(["home", "over"]), 1, -1)
    d["result"] = np.select([x > 0, x < 0, x == 0], ["win", "loss", "push"], "")
    d.to_csv(PICKS, index=False); k = d[d.result.isin(["win", "loss"])]
    print(f"{len(d)} picks, graded:", {m: f"{(q.result == 'win').sum()}-{(q.result == 'loss').sum()}" for m, q in k.groupby("market")},
          f"| {SURE:.0%}+ picks:", {m: f"{(q.result == 'win').sum()}-{(q.result == 'loss').sum()}" for m, q in k[k.chance >= SURE].groupby("market")}, "waiting", int((d.chance.ge(SURE) & d.result.isin(["", np.nan])).sum()))


def lines(days=3):
    """Lines for the games not yet played, using everything finished so far."""
    today = (pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=10)).date()
    up = pd.DataFrame([r for n in range(days) for r in pull.espn_day(today + dt.timedelta(n))])
    up = up[up.status == "STATUS_SCHEDULED"].drop_duplicates("event_id") if len(up) else up
    if up.empty: return print("no games scheduled")
    up["neutral"] = up.neutral.astype(str).eq("True")
    up[["home_id", "away_id"]] = up[["home_id", "away_id"]].astype(int); up["event_id"] = up.event_id.astype(int)
    book = pd.DataFrame({"spread": [home_line(x.details, x.home_abbr, x.away_abbr) for x in up.itertuples()], "total": pd.to_numeric(up.over_under, errors="coerce").to_numpy()}, index=up.event_id)
    (tab, ends, W), ok, w = setup(LIVE), d1(LIVE), json.load(open(WEIGHTS))
    n, up = len(up), up[up.home_id.isin(ok) & up.away_id.isin(ok)]
    tab["player_seasons"] = v3.add_rosters(tab["player_seasons"], LIVE, ok)
    d = features(LIVE, slim(tab, LIVE), ends, W, up)
    d = d[d.event_id.isin(up.event_id)].reset_index(drop=True); m, t = price(d, w)
    z = np.array([.5 * (1 + erf(x / w["sd_margin"] / 2 ** .5)) for x in m])
    half = lambda x: np.round(x * 2) / 2 + 0.0
    ml = lambda p: np.where(p >= .5, -100 * p / (1 - p), 100 * (1 - p) / p).round(0).astype(int)
    out = d[["date", "event_id", "home", "away", "neutral"]].assign(home_spread=half(-m), total=half(t), home_pts=((t + m) / 2).round(1), away_pts=((t - m) / 2).round(1),
        book_spread=d.event_id.map(book.spread), book_total=d.event_id.map(book.total), p_home_win=z.round(3), home_ml=ml(z.clip(.005, .995)), away_ml=ml(1 - z.clip(.005, .995)), margin_exact=m.round(2), total_exact=t.round(2))
    out["value"] = (out.margin_exact + out.book_spread).round(1); out["total_value"] = (out.total_exact - out.book_total).round(1)      # + = home / over
    d["open_m"], d["open_t"] = -out.book_spread, out.book_total
    for a, c in (("m", "chance"), ("t", "total_chance")): p = chance(d, w, a); out[c] = np.maximum(p, 1 - p).round(3)      # our side's chance, if the book's line is still the opener
    out.sort_values("date").to_csv("data/cbb/model_lines.csv", index=False); log_picks(out)
    print(f"{len(out)} games -> data/cbb/model_lines.csv ({n - len(out)} games against small schools left out)")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "test"
    if mode == "lines": lines(); sys.exit()
    d = all_features(*setup(seasons=ALL, pre_years=EVEN if mode in ("test", "walk") else range(2010, 2024)), seasons=ALL)
    if mode == "fit":
        d = add_opens(d); W = learn(d); W.update(learn_sure(d)); d["margin"], d["total"] = price(d, W); W["sd_margin"], W["sd_total"] = spreads(d[d.season >= FIRST])
        json.dump(W, open(WEIGHTS, "w"), indent=1); print("saved", WEIGHTS, "SD", round(W["sd_margin"], 2), round(W["sd_total"], 2)); sys.exit()
    if mode == "walk":
        d = add_opens(d)
        with ProcessPoolExecutor(4) as ex: k = pd.concat(ex.map(walk, [d] * 14, [s for s in sorted(d.season.unique()) if s >= 2013]))
        for n, q in (("spreads", k[k.market == "m"]), ("totals", k[k.market == "t"]), ("both, not design seasons", k[~k.season.isin(EVEN)]), ("both, 2024-27", k[k.season >= FIRST]), ("both", k)): print(f"walk-forward best picks, {n}: {q.won.mean() * 100:.1f}% of {len(q)}, said {q.chance.mean() * 100:.1f}%")
        sys.exit()
    d = add_opens(d); W = learn(d[d.season.isin(EVEN)]); W.update(learn_sure(d[d.season.isin(EVEN)])); d["margin"], d["total"] = price(d, W)
    for name, group in (("odd seasons 2011-21", ODD), ("2009 and 2022", NEW), ("2024-27", RECENT)):
        x = d[d.season.isin(group)]
        for a, c in (("m", "margin"), ("t", "total")):
            p, r = chance(x, W, a) - .5, x["real_" + a] - x["open_" + a]; k = (abs(p) >= SURE - .5) & r.notna() & (r != 0); won = pd.Series(np.sign(p), x.index) == np.sign(r)
            print(f"{name} {c:6s} BEST PICKS vs open: {won[k].mean() * 100:.1f}% of {k.sum()}", "by season", {int(s): f"{q.mean() * 100:.0f}% of {len(q)}" for s, q in won[k].groupby(x.season[k])})
            for at in ("open", "close"):
                line, gap = x[f"{at}_{a}"], x[c] - x[f"{at}_{a}"]; won = np.sign(gap) == np.sign(x["real_" + a] - line); live = x["real_" + a].ne(line)
                print(f"{name} {c:6s} vs {at:5s}", "  ".join(f"{e}+ pts: {won[k].mean() * 100:.1f}% of {k.sum()}" for e in (1, 1.5, 2.5) for k in [(gap.abs() >= e) & live]))
