"""NHL lines: moneyline, puck line and total for every game. Same recipe as models/cbb/v4.py, whose rating engine it borrows.
1. Team offense and defense ratings refit daily on expected goals, on goals, and on past closing lines (features()).
2. One regression puts our number where the closing line should be, a second one nudges it toward how games really end (learn()).
3. chance(): how likely each side is to win at the opening price, from the opener and our two gaps to it.
Only earlier days are used, never the closing line, starting goalie or result of the game being priced.
Usage: python models/nhl/model.py        -> learn on even seasons 2010-20, score the odd ones and 2022, then walk forward by part of the season
Margins and totals are in goals. A price becomes goals through a normal curve (SD_M, SD_T)."""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys
from concurrent.futures import ProcessPoolExecutor
from statistics import NormalDist
import numpy as np, pandas as pd
sys.path[:0] = ["models/nhl", "models/cbb"]
import data as N, v4, v3
SD_M, SD_T, EVEN = 2.45, 2.3, range(2010, 2021, 2)
inv = np.vectorize(lambda p: NormalDist().inv_cdf(min(max(p, .01), .99)) if p == p else np.nan, otypes=[float])
SHORT = {"Phoenix": "ARI", "Arizona": "ARI", "Arizonas": "ARI", "Anaheim": "ANA", "Atlanta": "ATL", "Boston": "BOS", "Buffalo": "BUF", "Calgary": "CGY", "Carolina": "CAR", "Chicago": "CHI", "Colorado": "COL", "Columbus": "CBJ", "Dallas": "DAL", "Detroit": "DET", "Edmonton": "EDM",
         "Florida": "FLA", "LosAngeles": "LAK", "Minnesota": "MIN", "Montreal": "MTL", "Nashville": "NSH", "NewJersey": "NJD", "NYIslanders": "NYI", "NYRangers": "NYR", "Ottawa": "OTT", "Philadelphia": "PHI", "Pittsburgh": "PIT", "SanJose": "SJS",
         "SeattleKraken": "SEA", "Seattle": "SEA", "St.Louis": "STL", "Tampa": "TBL", "TampaBay": "TBL", "Toronto": "TOR", "Vancouver": "VAN", "Vegas": "VGK", "Washington": "WSH", "Winnipeg": "WPG", "WinnipegJets": "WPG"}


def games():
    """Every game with its expected goals and lines, in day order. open_m, close_m (home margin) and open_t, close_t (total) are the prices in goals."""
    o, x = N.old_odds(), N.xg(); o["home"], o["away"] = (o[c].str.replace(" ", "").map(SHORT) for c in ("home", "away")); o = pd.concat([o[o.season < 2023], N.recent_odds()])
    d = x.merge(o.drop(columns=["season"]), on=["day", "home", "away"], how="left", suffixes=("", "_o")).drop_duplicates("game_id").sort_values(["day", "game_id"]).reset_index(drop=True)
    d["fg_h"], d["fg_a"] = d.hg_o.fillna(d.hg), d.ag_o.fillna(d.ag)                    # the final score as bets settle it: a shootout win counts as a goal
    for w in ("open", "close"):
        p, q = N.fair(d[f"{w}_ml_h"], d[f"{w}_ml_a"]), N.fair(d[f"{w}_over"], d[f"{w}_under"])
        hold, hold_t = N.prob(d[f"{w}_ml_h"]) + N.prob(d[f"{w}_ml_a"]), N.prob(d[f"{w}_over"]) + N.prob(d[f"{w}_under"])
        d[f"{w}_m"] = np.where((hold > 1) & (hold < 1.08) & (abs(d[f"{w}_ml_h"]) < 700), inv(p) * SD_M, np.nan)      # a book margin outside this range is a typo
        d[f"{w}_t"] = np.where((hold_t > 1) & (hold_t < 1.08) & d[f"{w}_tot"].between(4, 9), d[f"{w}_tot"] + inv(q) * SD_T, np.nan)
    ids = {t: i for i, t in enumerate(sorted(set(d.home) | set(d.away)))}
    return d.assign(home_id=d.home.map(ids), away_id=d.away.map(ids), neutral=False)


def last_days(g, side):
    """Days since each team's last game, 4 at most."""
    t = pd.concat([pd.DataFrame({"i": g.index, "team": g[f"{s}_id"], "day": g.day, "s": s}) for s in v4.SIDES]).sort_values("day", kind="stable")
    t["d"] = t.groupby("team").day.diff().dt.days.clip(upper=4).fillna(4); return t[t.s == side].set_index("i")["d"].reindex(g.index)


LAM = dict(x=12.0, g=40.0, mk=.5, dis=1.0); HL = dict(x=60.0, g=90.0, mk=20.0, dis=12.0); KEEP = .6
def features(G, season):
    """Everything known before each game of a season. G = games()."""
    prior = {k: {} for k in ("x", "g")}; g0 = G[G.season == season - 1].reset_index(drop=True); g = G[G.season == season].reset_index(drop=True); mu = {}
    pts = {"x": lambda q: q[["hx", "ax"]].to_numpy(float)[:, :, None], "g": lambda q: np.minimum(q[["fg_h", "fg_a"]].to_numpy(float), 6)[:, :, None]}
    for k in prior:
        mu[k] = np.nanmean(pts[k](g0)) if len(g0) else 2.8
        if len(g0): e = v4.rate(g0, pts[k](g0), {}, mu[k], LAM[k], 150.0, .2)[1]; m = np.mean([*e.values()], axis=0); prior[k] = {t: (r - m) * KEEP for t, r in e.items()}
    d = g.copy(); add = lambda n, o: d.__setitem__(f"{n}_m", o[:, 0, 0] - o[:, 1, 0]) or d.__setitem__(f"{n}_t", o[:, 0, 0] + o[:, 1, 0])
    R = {}
    for k in ("x", "g"): R[k] = v4.rate(g, pts[k](g), prior[k], mu[k], LAM[k], HL[k], .2)[0]; add(k, R[k])
    lines = np.stack([(g.close_t + g.close_m) / 2, (g.close_t - g.close_m) / 2], 1)[:, :, None]
    mix = (R["x"] + R["g"]) / 2; add("mk", v4.rate(g, lines, prior["x"], mu["x"], LAM["mk"], HL["mk"], .2)[0])
    add("md", mix + v4.rate(g, lines - mix, {}, 0.0, LAM["dis"], HL["dis"])[0])
    for a, sign in (("m", -1), ("t", 1)):
        real = d.fg_h + sign * d.fg_a; luck = (d.hg - d.hx) + sign * (d.ag - d.ax)
        d["luck_" + a] = v3.form(d, luck, 12, sign)
        for n in (1, 3, 8): d[f"gap{n}_{a}"] = v3.form(d, d["close_" + a] - d["md_" + a], n, sign); d[f"beat{n}_{a}"] = v3.form(d, (real - d["close_" + a]).clip(-5, 5), n, sign)
        d["real_" + a] = real
    h, a = last_days(G, "home")[G.season == season].to_numpy(), last_days(G, "away")[G.season == season].to_numpy()
    d["b2b_m"], d["b2b_t"] = (a == 1) * 1.0 - (h == 1), (a == 1) * 1.0 + (h == 1); d["rest_m"], d["rest_t"] = h - a, h + a
    d["week"] = (d.day - d.day.min()).dt.days / 7; d["po"] = d.playoff.astype(float)
    return d


def table(seasons, G=None):
    G = games() if G is None else G
    with ProcessPoolExecutor(4) as ex: return pd.concat(ex.map(features, [G] * len(seasons), seasons), ignore_index=True)


# ---- our number, and the chance each side wins at the book's price
COLS = ["md", "mk", "x", "g", "gap1", "gap3", "gap8", "beat3", "beat8", "b2b", "rest", "luck"]
EXTRA = {"m": ["x", "g"], "p": ["x", "g"], "t": ["x", "g", "b2b", "luck", "early", "size"]}      # besides our gap to the book: how far the raw ratings are from it, tired teams, shooting luck
BETS, MIN_EV, axis = {"m": "moneyline", "p": "puck line", "t": "total"}, .04, lambda b: "t" if b == "t" else "m"


def design(d, a):
    X = d[[f"{c}_{a}" for c in COLS]].to_numpy(float); e = np.exp(-d.week.to_numpy(float) / 4); X[:, 1:4] -= X[:, :1]
    return np.c_[X, X[:, 1:4] * e[:, None], e]


def number(d, W, b): return v4.use(design(d, axis(b)), W["line_" + axis(b)])      # where the closing line should be, in goals
def fit_number(d, a): ok = d["close_" + a].notna().to_numpy(); return v4.ridge(design(d, a)[ok], d["close_" + a].to_numpy(float)[ok], 5.0, .3)


def book(d, b, at):
    """Price of the home side (or over), of the other side, and by how much the first one won."""
    if b == "p": return d.pl_h_odds, d.pl_a_odds, d.real_m + d.pl_h
    if b == "m": return d[f"{at}_ml_h"], d[f"{at}_ml_a"], d.real_m
    return d[f"{at}_over"], d[f"{at}_under"], d.real_t - d[f"{at}_tot"]


def inputs(d, W, b, at):
    a = axis(b); line = d[f"{at}_{a}"].to_numpy(float); gap = number(d, W, b) - line; e = np.exp(-d.week.to_numpy(float) / 6)
    x = {"x": d["x_" + a] - line, "g": d["g_" + a] - line, "b2b": d["b2b_" + a], "luck": d["luck_" + a], "early": gap * e, "size": line - 5.5}
    return np.column_stack([gap] + [x[c] for c in EXTRA[b]]).astype(float)


def logit(X, y, off, lam=20.0):
    """Corrections to the book's own chance (off, in log odds). The last weight is the lean to the home side or the over."""
    sd = X.std(0) + 1e-9; Z, w = np.c_[X / sd, np.ones(len(X))], np.zeros(X.shape[1] + 1)
    for _ in range(15):
        q = 1 / (1 + np.exp(-Z @ w - off)); w -= np.linalg.solve((Z * (q * (1 - q))[:, None]).T @ Z + lam * np.eye(len(w)), Z.T @ (q - y) + lam * w)
    return [*map(float, w[:-1] / sd), float(w[-1])]


def learn(d, bets=(("m", "open"), ("m", "close"), ("p", "close"), ("t", "open"), ("t", "close"))):
    """Our number is learned on all of d. The chances are learned on numbers made without the season being priced."""
    S = [s for s in sorted(d.season.unique()) if d[d.season == s].close_m.notna().sum() > 200]; W = {"line_" + a: fit_number(d, a) for a in "mt"}
    one = {s: {"line_" + a: fit_number(d[d.season != s], a) for a in "mt"} for s in S}; q = pd.concat([d[d.season == s] for s in S])
    for b, at in bets:
        X = np.concatenate([inputs(d[d.season == s], one[s], b, at) for s in S]); h, v, r = book(q, b, at); f = N.fair(h, v)
        ok = np.isfinite(X).all(1) & np.isfinite(f) & r.notna().to_numpy() & (r != 0).to_numpy()
        W[f"{b}_{at}"] = logit(X[ok], (r > 0).to_numpy()[ok].astype(float), np.log(f / (1 - f))[ok])
    return W


def picks(d, W, b, at):
    """Best side of every game at the book's price: its chance, the chance it needs, expected and actual profit per $1."""
    X, w = inputs(d, W, b, at), W[f"{b}_{at}"]; h, v, r = book(d, b, at); f = N.fair(h, v); p = 1 / (1 + np.exp(-X @ np.array(w[:-1]) - w[-1] - np.log(f / (1 - f))))
    eh, ev = p * (1 + N.pay(h)) - 1, (1 - p) * (1 + N.pay(v)) - 1; first = eh >= ev; win, price = np.where(first, r > 0, r < 0), np.where(first, h, v)
    o = pd.DataFrame({"season": d.season, "day": d.day, "part": part(d), "bet": b, "at": at, "first": first, "chance": np.where(first, p, 1 - p), "need": N.prob(price), "ev": np.maximum(eh, ev), "push": r == 0, "won": win, "roi": np.where(r == 0, 0, np.where(win, N.pay(price), -1))}, index=d.index)
    return o[np.isfinite(p) & r.notna()]


def part(d):
    """Thirds of the regular season, then the playoffs."""
    last = d[~d.playoff].groupby("season").week.max(); x = d.week / d.season.map(last)
    return np.select([d.playoff, x <= 1 / 3, x <= 2 / 3], ["4 playoffs", "1 early", "2 mid"], "3 late")


def show(z):
    k = ~z.push; return f"{z.won[k].mean() * 100:.1f}% right, needs {z.need.mean() * 100:.1f}%, ROI {z.roi.mean() * 100:+.1f}% +- {z.roi.std() / max(len(z), 1) ** .5 * 100:.1f} ({len(z)})"


def walk(a): d, s = a; W = learn(d[d.season < s]); x = d[d.season == s]; return pd.concat([picks(x, W, b, at) for b, at in ALL])
ALL = (("m", "open"), ("m", "close"), ("p", "close"), ("t", "open"), ("t", "close"))
if __name__ == "__main__":
    np.seterr(all="ignore"); d = table(range(2009, 2028)); d = d[d.close_m.notna() & (d.season >= 2009)]; W = learn(d[d.season.isin(EVEN)]); new, late = d[~d.season.isin(EVEN) & (d.season < 2023)], d[d.season >= 2023]
    with ProcessPoolExecutor(4) as ex: K = pd.concat(ex.map(walk, [(d, s) for s in sorted(d.season.unique()) if s >= 2012]))
    for b, at in ALL:
        o = picks(new, W, b, at) if b != "p" else picks(new[new.pl_h_odds.notna()], W, b, at); k = K[(K.bet == b) & (K["at"] == at)]
        print(f"\n{BETS[b]} at the {at}: test seasons {show(o[o.ev > MIN_EV])}\n  walk-forward {show(k[k.ev > MIN_EV])} | " + " ".join(f"{s % 100}:{q.roi.mean() * 100:+.0f}%" for s, q in k[k.ev > MIN_EV].groupby("season")))
        o = picks(late, W, b, at); print(f"  2022-23 on, same weights: {show(o[o.ev > MIN_EV])} | this season {show(o[(o.ev > MIN_EV) & (o.season == 2027)])}")
        for n, q in k[k.ev > MIN_EV].groupby("part"): print("   ", n, show(q))
