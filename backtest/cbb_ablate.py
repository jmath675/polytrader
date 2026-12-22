"""Takes one input at a time out of the CBB model (models/cbb/v3.py plus the two totals inputs of PR 65), refits every weight, and scores what is lost.
Daily refits like the live model. Blend weights are fit on three seasons and scored on the fourth, so all of 2024-27 is scored held out.
Preseason weights are refit on 2010-2023. Rosters are as known each day, like the live model (v3.py's own backtest uses full-season rosters, which flatters it).
Bar, set before running: an input STICKS if taking it out raises the miss vs the result by 0.01+ points
with t 2+ (days as clusters) and in 3 of 4 seasons. It is DEAD if t is under 1. Between the two = WEAK. Miss vs the closing line is shown as a second, less noisy view.
Usage: python backtest/cbb_ablate.py [predictions.pkl]   (about 3 minutes)"""
import os, sys
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
sys.path.insert(0, "models/cbb")
import ratings as R, v3 as V
V.LUCK0 = V.LUCK    # games() changes V.LUCK
SEASONS, ROSTER = (2024, 2025, 2026, 2027), ["own", "kept", "lost", "tin", "conf"]
FULL = dict(luck=V.LUCK, ot=True, feats=ROSTER, home="fit", hl=V.P["half_life"], mhl=V.MARKET["half_life"])
# variant -> what changes in the ratings; variants missing here only change the blend (see BLEND)
FITS = {"full": {}, "3pt luck": dict(luck=0), "overtime": dict(ot=False), "home edge": dict(home=0), "home edge learned (fixed 3.0)": dict(home=3.0),
        "game age, results": dict(hl=1e5), "game age, lines": dict(mhl=1e5), "last season's rating": dict(feats=ROSTER[1:]),
        "players kept": dict(feats=["own", "lost", "tin", "conf"]), "players lost": dict(feats=["own", "kept", "tin", "conf"]), "players kept and lost": dict(feats=["own", "tin", "conf"]),
        "transfers in": dict(feats=["own", "kept", "lost", "conf"]), "all roster inputs": dict(feats=["own", "conf"]),
        "conference average": dict(feats=ROSTER[:4]), "whole preseason rating": dict(feats=[])}
BLEND = {"results ratings": "own", "closing-line ratings": "mkt", "recent result vs closing total": "ats", "recent line vs our number": "sur", "both recent totals inputs": "ats sur"}
SAME = {"recent result vs closing total", "recent line vs our number", "both recent totals inputs"}    # totals only


def daily(g, src, prior, lam, half_life, home="fit"):
    """prior = {day: {team: (off, def)}}, each used until the next. Refit every day on earlier days only. Same answer as R.run(step=1), but yesterday's sums are decayed instead of rebuilt. Returns (margin, total)."""
    teams = pd.Index(sorted(set(g.home_id) | set(g.away_id) | set(next(iter(prior.values()), {})))); n = len(teams); P = 2 * n + 2
    pen, pr = np.full(P, float(lam)), np.zeros(P)
    pen[2 * n], pr[2 * n], pen[2 * n + 1], pr[2 * n + 1] = 1e-6, 71.0, 50.0 if home == "fit" else 1e9, 3.0 if home == "fit" else home

    def rows(x):
        hi, ai, m = teams.get_indexer(x.home_id), teams.get_indexer(x.away_id), len(x)
        X, r = np.zeros((2 * m, P)), np.arange(m)
        X[r, hi] = 1; X[r, n + ai] = -1; X[r, 2 * n + 1] = ~x.neutral.to_numpy(); X[m + r, ai] = 1; X[m + r, n + hi] = -1; X[:, 2 * n] = 1
        return X
    A, b, out, by = np.zeros((P, P)), np.zeros(P), [], dict(list(src.groupby("day")))
    for day in pd.date_range(g.day.min(), g.day.max()):
        y = by.get(day - pd.Timedelta(days=1))
        if y is not None:
            X = rows(y); A += X.T @ X; b += X.T @ np.r_[y.home_score, y.away_score]
        A *= 0.5 ** (1 / half_life); b *= 0.5 ** (1 / half_life)
        for t, (o, d_) in prior.get(day, {}).items():
            k = teams.get_loc(t); pr[k], pr[n + k] = o, d_
        z = g[g.day == day]
        if len(z):
            p = rows(z) @ np.linalg.solve(A + np.diag(pen), b + pen * pr); m = len(z)
            out.append(pd.DataFrame({"m": p[:m] - p[m:], "t": p[:m] + p[m:]}, index=z.index))
    return pd.concat(out).reindex(g.index)


def old_games(tab, s):
    """R.load for any season, from the history file."""
    g = tab["games"]; g = g[(g.season == s) & (g.status_type_name == "STATUS_FINAL")].dropna(subset=["home_score", "away_score"])
    g = g.rename(columns={"game_id": "event_id", "neutral_site": "neutral"})[["event_id", "date", "neutral", "home_id", "away_id", "home_score", "away_score"]].copy()
    g["neutral"] = g.neutral.astype(str).eq("True"); g["date"] = pd.to_datetime(g.date, utc=True); g["day"] = (g.date - pd.Timedelta(hours=10)).dt.floor("D")
    cnt = pd.concat([g.home_id, g.away_id]).value_counts(); d1 = set(cnt[cnt >= 10].index)
    return g[g.home_id.isin(d1) & g.away_id.isin(d1)].sort_values("date").reset_index(drop=True)


def games(tab, s, luck, ot):
    g = R.load(s) if s >= 2019 else old_games(tab, s)
    g = g.drop(columns="period", errors="ignore")
    if ot and s >= 2024:    # box scores show overtime for every season they cover: 200 player minutes plus 25 per overtime
        mins = pd.read_csv(f"data/cbb/box_{s}.csv.gz", usecols=["event_id", "team_id", "MIN"], low_memory=False)
        mins = mins.assign(MIN=pd.to_numeric(mins.MIN, errors="coerce")).groupby(["event_id", "team_id"]).MIN.sum().groupby("event_id").max()
        g["period"] = 2 + ((g.event_id.map(mins).fillna(200) - 200) / 25).round().clip(0, 6)
    V.LUCK = luck
    return V.deluck(g, tab["team_box"][tab["team_box"].season == s])


def features(end, tab, s):
    """The preseason inputs, one column each: run V.preseason with one weight on at a time."""
    at = lambda name, k: tab[name][tab[name].season == k]
    out = {}
    for f in ROSTER:
        V.OFF = V.DEF = {k: float(k == f) for k in ROSTER}
        out[f] = V.preseason(end, at("player_seasons", s - 1), at("player_seasons", s), V.conferences(at("games", s)))
    d = {k: pd.DataFrame({f: {t: v[k] for t, v in out[f].items()} for f in ROSTER}) for k in (0, 1)}
    return d


def chain(key):
    """Games, preseason inputs and season-end ratings for one (luck, overtime) setting: {season: (games, inputs, end ratings)}."""
    end, out = None, {}
    for s in range(2009, 2028):
        g, f = games(TAB, s, *key), features(end, TAB, s) if end else None
        prior = {t: (V.CARRY * o, V.CARRY * d) for t, (o, d) in (end or {}).items()}
        end = {t: (o, d) for t, o, d in zip(*R.fit(g, g.day.max() + pd.Timedelta(days=1), prior, **V.P)[:3])}
        out[s] = g, f, end
    return key, out


def priors(ch, s, feats, w):
    """{day: preseason ratings}, a player counting once he has appeared on an earlier day. Rosters refresh daily for 40 game days, then weekly."""
    if not feats: return {}
    at = lambda name, k: TAB[name][TAB[name].season == k]
    b = pd.read_csv(f"data/cbb/box_{s}.csv.gz", usecols=["event_id", "team_id", "athlete_id", "MIN"], low_memory=False)
    b = b[pd.to_numeric(b.MIN, errors="coerce") > 0].assign(day=lambda x: x.event_id.map(R.finals(s).set_index("event_id").day)).dropna(subset=["day"])
    first, conf, last = b.groupby(["team_id", "athlete_id"]).day.min().reset_index(), V.conferences(at("games", s)), at("player_seasons", s - 1)
    V.OFF, V.DEF = ({k: 0.0 for k in ROSTER} | dict(zip(feats, x)) for x in w)
    return {day: V.preseason(ch[s - 1][2], last, first[first.day < day], conf) for i, day in enumerate(sorted(ch[s][0].day.unique())) if i < 40 or i % 7 == 0}


def preseason_weights(ch, feats):
    """Least squares of the season-end rating on the preseason inputs, 2010-2023, for offense and defense."""
    w = []
    for k in (0, 1):
        X = pd.concat([ch[s][1][k].assign(y=pd.Series({t: v[k] for t, v in ch[s][2].items()})) for s in range(2010, 2024)]).dropna()
        w.append(np.linalg.lstsq(X[feats].to_numpy(), X.y.to_numpy(), rcond=None)[0] if feats else np.zeros(0))
    return w


def job(j):
    """One season of one daily fit: j = (luck, ot, inputs, home, half life, on closing lines?, season)."""
    luck, ot, feats, home, hl, lines, s = j
    g, prior = CH[luck, ot][s][0], priors(CH[luck, ot], s, feats, W[luck, ot, feats])
    r = daily(g, V.market(g, s) if lines else g, prior, (V.MARKET if lines else V.P)["lam"], hl, home)
    return j, r.assign(event_id=g.event_id.to_numpy())


def all_ratings():
    """{variant: table of raw margins and totals of both fits}, and the full model's preseason weights."""
    global TAB, CH, W    # set before each pool starts, so workers inherit them
    conf = {n: {**FULL, **c} for n, c in FITS.items()}
    key = lambda c, lines, s: (c["luck"], c["ot"], tuple(c["feats"]), c["home"], c["mhl" if lines else "hl"], lines, s)
    TAB = V.tables()
    with ProcessPoolExecutor(4) as ex: CH = dict(ex.map(chain, sorted({(c["luck"], c["ot"]) for c in conf.values()})))
    W = {(l, o, f): preseason_weights(CH[l, o], list(f)) for l, o, f in {key(c, 0, 0)[:3] for c in conf.values()}}
    jobs = list(dict.fromkeys(key(c, lines, s) for c in conf.values() for lines in (False, True) for s in SEASONS))
    with ProcessPoolExecutor(4) as ex: got = dict(ex.map(job, jobs))
    def table(c, lines, u): return pd.concat([got[key(c, lines, s)] for s in SEASONS]).set_index("event_id").set_axis([u, u + "_t"], axis=1)
    return {n: table(c, False, "own").join(table(c, True, "mkt")).reset_index() for n, c in conf.items()}, W[V.LUCK0, True, tuple(ROSTER)]


def form(d, v, n):
    """Each team's average of v over its last n games on earlier days, pulled to 0 with n/2 games of weight, home + away (totals only). As in PR 65."""
    x = pd.concat([pd.DataFrame({"s": d.season.values, "day": d.day.values, "t": d[c].values, "v": v.to_numpy(float)}) for c in ("home_id", "away_id")], ignore_index=True)
    p = x.sort_values("day", kind="stable").groupby(["s", "t"]).v.transform(lambda y: y.shift().rolling(n, min_periods=1).sum() / (y.shift().rolling(n, min_periods=1).count() + n / 2)).fillna(0).sort_index().to_numpy()
    return pd.Series(p[:len(d)] + p[len(d):], d.index)


def fit_predict(d, X, y):
    """Least squares on three seasons, predictions for the fourth, four times. Only games with a closing line count toward the fit:
    the few hundred without one are mostly blowouts of small schools, and they alone flip the weights."""
    p, X = np.full(len(d), np.nan), X.to_numpy(float)
    for s in SEASONS:
        k = (d.season != s).to_numpy() & d.close.notna().to_numpy(); ok = k & np.isfinite(X).all(axis=1) & y.notna().to_numpy()
        q = (d.season == s).to_numpy(); p[q] = X[q] @ np.linalg.lstsq(X[ok], y[ok], rcond=None)[0]
    return p


def base_table():
    d = pd.concat([R.load(s).assign(season=s) for s in SEASONS], ignore_index=True)
    l = pd.concat([pd.read_csv(f"data/cbb/lines_{s}.csv.gz") for s in SEASONS]).drop_duplicates("event_id").set_index("event_id")
    d["res"], d["res_t"] = d.home_score - d.away_score, d.home_score + d.away_score
    for c in ("open", "close"): d[c], d[c + "_t"] = -d.event_id.map(l[c + "_spread"]), d.event_id.map(l[c + "_total"])
    return d[["event_id", "season", "day", "home", "away", "home_id", "away_id", "neutral", "res", "res_t", "open", "open_t", "close", "close_t"]]


def predict(d, r, drop=""):
    """Held-out (margin, total) for ratings r, with the blend inputs named in drop left out."""
    drop = drop.split(); r = r.set_index("event_id").reindex(d.event_id).reset_index(drop=True)
    m = fit_predict(d, r[[c for c in ("own", "mkt") if c not in drop]], d.res)
    T = r[[c + "_t" for c in ("own", "mkt") if c not in drop]].assign(one=1.0)
    base = pd.Series(fit_predict(d, T, d.res_t), d.index)
    if "sur" not in drop:
        for n in (1, 3, 8): T[f"sur{n}"] = form(d, d.close_t - base, n)
    if "ats" not in drop: T["ats"] = form(d, d.res_t - d.close_t, 10)
    return m, fit_predict(d, T, d.res_t)


def score(d, full, p, y, close):
    """Extra miss without the input (above 0 = the input helps), t with days as clusters, and per season."""
    k = d[close].notna() & np.isfinite(p) & np.isfinite(full); z = d[k]
    x = (z[y] - p[k]).abs() - (z[y] - full[k]).abs()
    def t(v):
        s = (v - v.mean()).groupby(z.day).sum(); return v.mean() * len(v) / max((s ** 2).sum(), 1e-12) ** .5
    c = (z[close] - p[k]).abs() - (z[close] - full[k]).abs(); by = x.groupby(z.season).mean()
    v = "STICKS" if x.mean() >= .01 and t(x) >= 2 and (by > 0).sum() >= 3 else "DEAD" if t(x) < 1 else "WEAK"
    return dict(extra=x.mean(), t=t(x), **{str(s)[2:]: b for s, b in by.items()}, vs_close=c.mean(), t_close=t(c), verdict=v)


if __name__ == "__main__":
    fits, w = all_ratings()
    d = base_table(); P = {n: predict(d, r) for n, r in fits.items()} | {n: predict(d, fits["full"], c) for n, c in BLEND.items()}
    if len(sys.argv) > 1: pd.to_pickle((d, fits, P), sys.argv[1])
    print("preseason weights", ROSTER, [x.round(3).tolist() for x in w])
    for i, (u, name) in enumerate((("", "SPREAD"), ("_t", "TOTAL"))):
        k = d["close" + u].notna(); f = lambda p: (d["res" + u] - p)[k].abs().mean()
        print(f"{name} n {k.sum()} miss: model {f(P['full'][i]):.3f}, open {f(d['open' + u]):.3f}, close {f(d['close' + u]):.3f}")
        r = pd.DataFrame({n: score(d, P["full"][i], p[i], "res" + u, "close" + u) for n, p in P.items() if n != "full" and (u or n not in SAME)}).T
        print(r.to_string(float_format=lambda v: f"{v:.3f}"))
        o, c, y = d["open" + u], d["close" + u], d["res" + u]; e = P["full"][i] - o
        for lab, q in (("all", c.notna()), ("without lines that moved 6+", (c - o).abs() < 6)):
            q = q & (e.abs() >= 3) & (y != o); print(f"picks 3+ points off the opener, {lab}: {(np.sign(e[q]) == np.sign((y - o)[q])).mean():.1%} on {q.sum()}")
