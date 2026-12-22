"""Is the NFL / CBB model's confidence honest, which inputs survive strict tests, and do only its strongest picks make money?
Forecasts and inputs come from all_in.py's builders. NFL stops at week 15 of 2026. Everything is learned on earlier seasons and scored on later ones.
  1 honest   share of the model's gap to the closing line that results bear out (1 = trust it, 0 = noise), and stated vs real win rate
  2 inputs   every variable alone on the older seasons, kept at 10% false discoveries; the kept ones together must then help on newer seasons
  3 picks    vs the sportsbook close: biggest gaps; biggest gaps where both rating sets agree; and a learned "will this pick win" chance (logistic, trees)
  4 prices   the same picks at real Polymarket US prices (buy price + fee)
Bars, set before running. Inputs: miss 0.02+ lower, t <= -2. Picks: PASS = p < .05 / tests against break-even; LEAD = 53%+, p < .05 and above
break-even in both halves. Polymarket US: +2c a bet, t >= 2, 100+ bets, both halves up.
Usage: python models/tests/confidence.py nfl|cbb [cache.pkl]   (needs scikit-learn; a few minutes, under a minute from the cache)"""
import os, pickle, sys
import all_in as A    # before numpy: it holds numpy to one core per job, without that this is 20 times slower
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier as Trees
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
import cbb_us as C, nfl_thin as T
from nfl_spots import BE, p_above
TOP, HOURS = (.20, .10, .05), {"nfl": (120, 72, 24, 6, 1), "cbb": (24, 18, 12, 6, 1)}
SET = {"nfl": dict(old=(2004, 2019), new=(2020, 2026), test=range(2015, 2027), half=2021, sd={"": T.SD_M, "_t": T.SD_T}),
       "cbb": dict(old=(2024, 2025), new=(2026, 2027), test=(2025, 2026, 2027), half=2026, sd={"": C.SD["full_game_spread"], "_t": C.SD["full_game_total"]})}
# inputs that favour a side (flipped to face our pick); the others describe the game
SIDED = ["qb", "out", "missing", "rest"] + [f"{a} surprise, last {n}" for a in ("result", "line") for n in (3, 8)]
GAME = ["other", "week", "division", "neutral", "indoor", "wind", "season_day", "games", "conference"]


def build(sport):
    """all_in's games, inputs and Polymarket US main lines, without its fitting."""
    out = {}
    def run(d, F, *_):
        out.update(d=d.copy(), F=F)
        return d.assign(**{f"{g}_{k}{u}": np.nan for g in ("result", "close", "beat") for k in A.KINDS for u in ("", "_t")}), None
    def us(x_at, *_): out["x"] = {h: x_at(h) for h in HOURS[sport]}
    A.run, A.us = run, us
    getattr(A, sport)()
    if sport == "nfl":
        import nfl_bigplay as B
        g = B.games().set_index("game_id").loc[out["d"].game_id]; w = B.N.walk(g.reset_index(), 2004).set_index("game_id").reindex(out["d"].game_id)
        out["d"]["own"], out["d"]["own_t"] = w.m.to_numpy(), w.t.to_numpy()
    return out


def slope(x, y, day):
    """y = b x, and t with each day's games as one cluster."""
    b = (x * y).sum() / (x ** 2).sum(); s = (x * (y - b * x)).groupby(np.asarray(day)).sum()
    return b, b * (x ** 2).sum() / (s ** 2).sum() ** .5


def kept(p, q=.10):
    """Benjamini-Hochberg: which p-values survive when a share q of the finds may be false."""
    p = np.asarray(p); o = np.argsort(p); ok = p[o] <= q * np.arange(1, len(p) + 1) / len(p); out = np.zeros(len(p), bool)
    if ok.any(): out[o[:np.flatnonzero(ok).max() + 1]] = True
    return out


def facing(f, gap):
    """What the pick-winner models see: size of the gap and every input from our pick's side."""
    s = np.sign(gap)
    return pd.DataFrame({"gap": gap.abs(), "over_or_home": s} | {c: f[c] * s for c in SIDED if c in f} | {c: f[c] for c in GAME if c in f}).fillna(0)


def learners():
    return {"logistic": make_pipeline(StandardScaler(), LogisticRegression(C=.01, max_iter=500)), "trees": Trees(max_depth=3, learning_rate=.03, max_iter=100, min_samples_leaf=100, l2_regularization=20, random_state=0)}


def half_ok(w, late): return min(w[~late].mean(), w[late].mean()) > BE if late.any() and (~late).any() else False


def study(sport, S):
    k, d, F, base = SET[sport], S["d"], S["F"], {"": "spread", "_t": "total"}
    honest, finds, picks, rules = [], [], [], {}
    for u, name in base.items():
        z = d[d["close" + u].notna() & d["base" + u].notna() & d["own" + u].notna() & (d.season >= k["old"][0])].copy(); f = F[u][0].loc[z.index]; f = f.loc[:, ~f.columns.duplicated()]
        z["gap"], z["y"] = z["base" + u] - z["close" + u], z["res" + u] - z["close" + u]; new = z.season.between(*k["new"]); sd = k["sd"][u]
        # 1 honest
        q = z[z.season.isin(k["test"]) & (z.y != 0) & (z.gap != 0)]; b, t = slope(q.gap, q.y, q.day); big = q.gap.abs() >= q.gap.abs().quantile(.8)
        b2, t2 = slope(q.gap[big], q.y[big], q.day[big]); said = pd.Series(C.cdf(q.gap.abs() / sd), q.index); won = q.y * q.gap > 0
        honest.append((name, len(q), b, t, b2, t2, said[big].mean(), won[big].mean(), said.mean(), won.mean(), q.y.std(), sd))
        # 2 inputs
        for goal, y in (("result", z["res" + u] - z["base" + u]), ("beat close", z.y)):
            X = f.loc[:, f[~new].std() > 0]; m, s = X[~new].mean(), X[~new].std(); X = (X - m) / s; yc = y - y[~new].mean()
            p = [2 * (1 - C.cdf(abs(slope(X.loc[~new, c], yc[~new], z.day[~new])[1]))) for c in X]; use = X.columns[kept(p)]
            row = [name, goal, X.shape[1], len(use), 0., np.nan]
            if len(use):
                w = A.Ridge(X.loc[~new, use].to_numpy(), y[~new].to_numpy()); ref = y[new]; e = (ref - w.predict(X.loc[new, use].to_numpy())).abs() - ref.abs()
                row[4:] = e.mean(), A.tstat(e, z.day[new])
                agree = [np.sign(slope(X.loc[~new, c], yc[~new], z.day[~new])[0]) * slope(X.loc[new, c], yc[new], z.day[new])[1] for c in use]
                row += [sum(a >= 2 for a in agree), ", ".join(use[np.argsort(p_)[:4]] if len(p_ := np.asarray(p)[kept(p)]) else [])]
            finds.append(row)
        # 3 picks, thresholds and learners from earlier seasons only
        z["agree"] = np.sign(z["own" + u] - z["close" + u]) == np.sign(z.gap); live = z[(z.y != 0) & (z.gap != 0)]; X = facing(f.loc[live.index], live.gap); won = live.y * live.gap > 0
        flag = {}
        for s in k["test"]:
            a, now = live.season < s, live.season == s
            for c in TOP: flag.setdefault(f"gap top {c:.0%}", []).append(live.index[now & (live.gap.abs() >= live.gap[a].abs().quantile(1 - c))])
            flag.setdefault("gap top 20%, both agree", []).append(live.index[now & live.agree & (live.gap.abs() >= live.gap[a].abs().quantile(.8))])
            for n, L in learners().items():
                L.fit(X[a], won[a]); pa, pn = L.predict_proba(X[a])[:, 1], pd.Series(L.predict_proba(X[now])[:, 1], live.index[now])
                for c in TOP[:2]: flag.setdefault(f"{n} top {c:.0%}", []).append(pn.index[pn >= np.quantile(pa, 1 - c)])
                if s == k["test"][-1]: rules[u, n] = L, np.quantile(pa, .8)
        rules[u, "cut"] = {c: live.gap[live.season < k["test"][-1]].abs().quantile(1 - c) for c in TOP}
        # second look at a learned rule: train on the test seasons, score the older ones it has never been scored on (NFL only, CBB has none)
        if u == "" and sport == "nfl":
            a = live.season.isin(k["test"]); L = learners()["logistic"].fit(X[a], won[a]); i = live.index[~a][L.predict_proba(X[~a])[:, 1] >= np.quantile(L.predict_proba(X[a])[:, 1], .9)]
            back = f"spread logistic top 10%, trained on newer seasons, scored on {k['old'][0]}-{k['test'][0] - 1}: {won[i].mean():.1%} of {len(i)}, p {p_above(won[i].sum(), len(i)):.2f}"
        for n, i in flag.items():
            i = np.concatenate(i); w = won[i]; late = live.season[i] >= k["half"]
            picks.append((name, n, len(w), w.mean(), p_above(w.sum(), len(w)), w[~late].mean(), w[late].mean(), half_ok(w, late)))
    pd.set_option("display.width", 250)
    H = pd.DataFrame(honest, columns=["bet", "n", "share_true", "t", "share_top20", "t_top20", "said_top20", "won_top20", "said_all", "won_all", "sd_real", "sd_used"]); print(H.round(3).to_string(index=False))
    I = pd.DataFrame([r + [0, ""][:8 - len(r)] for r in finds], columns=["bet", "goal", "tried", "kept", "miss_change", "t", "hold_up", "top"]); I["ok"] = (I.miss_change <= -.02) & (I.t <= -2); print(I.round(3).to_string(index=False))
    P = pd.DataFrame(picks, columns=["bet", "rule", "n", "win", "p", "early", "late", "halves"]); P["PASS"] = (P.p < .05 / len(P)) & (P.win > BE); P["LEAD"] = (P.win >= .53) & (P.p < .05) & P.halves
    print(f"picks vs close: {P.PASS.sum()} pass, {P.LEAD.sum()} leads of {len(P)}; all together {np.average(P.win, weights=P.n):.1%}"); print(P.sort_values("p").head(6).round(3).to_string(index=False))
    if sport == "nfl": print(back)
    return rules


def prices(sport, S, rules):
    d, F, rows = S["d"], S["F"], []
    for h, x0 in S["x"].items():
        for u, kind in (("", "full_game_spread"), ("_t", "full_game_total")):
            x = x0[x0.type == kind].reset_index(drop=True); s = x.sign if not u else 1; i = x.row.to_numpy(); f = F[u][0]; f = f.loc[:, ~f.columns.duplicated()].iloc[i].reset_index(drop=True)
            home = pd.Series(d["base" + u].to_numpy()[i] - (s * x.mkt).to_numpy()); own = d["own" + u].to_numpy()[i] - (s * x.mkt).to_numpy(); up = home * s > 0
            fee = lambda c: C.FEE * c * (100 - c) / 100
            x["cost"] = np.where(up, x.l + fee(x.l), x.s + fee(x.s)); x["pnl"] = 100 * np.where(up, x.won, 1 - x.won) - x.cost
            g, cut = home.abs(), rules[u, "cut"]; pick = {f"gap top {c:.0%}": g >= cut[c] for c in TOP} | {"gap top 20%, both agree": (g >= cut[.2]) & (np.sign(own) == np.sign(home))}
            for n in learners(): L, c = rules[u, n]; pick[f"{n} top 20%"] = pd.Series(L.predict_proba(facing(f, home))[:, 1] >= c)
            for n, m in pick.items():
                b = x[m & home.notna()].sort_values("tip"); v = b.pnl.to_numpy(); j = len(v) // 2
                if len(v) >= 10: rows.append((kind[10:], n, h, len(v), v.mean(), v.mean() / (v.std(ddof=1) / len(v) ** .5), v[:j].mean(), v[j:].mean()))
    r = pd.DataFrame(rows, columns=["bet", "rule", "h", "bets", "cents", "t", "half1", "half2"]); r["ok"] = (r.cents >= 2) & (r.t >= 2) & (r.bets >= 100) & (r.half1 > 0) & (r.half2 > 0)
    print(f"Polymarket US: {r.ok.sum()} of {len(r)} pass, all bets together {np.average(r.cents, weights=r.bets):+.1f}c"); print(r.sort_values("t", ascending=False).head(6).round(1).to_string(index=False))


if __name__ == "__main__":
    assert kept([.001, .5, .02, .9]).tolist() == [True, False, True, False] and not kept([.2, .3]).any()
    q = facing(pd.DataFrame({"rest": [2., 2.], "week": [5, 5]}), pd.Series([3., -3.])); assert q.rest.tolist() == [2, -2] and q.week.tolist() == [5, 5]
    sport, cache = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""
    if cache and os.path.exists(cache): S = pickle.load(open(cache, "rb"))
    else:
        S = build(sport)
        if cache: pickle.dump(S, open(cache, "wb"))
    prices(sport, S, study(sport, S))
