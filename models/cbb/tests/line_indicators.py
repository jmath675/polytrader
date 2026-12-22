"""New CBB model inputs built from past sportsbook lines. Every input uses only games from earlier days, refit daily like the live model.
Weights fit on 2024-25, scored on 2026 and 2027 (season = end year). Two scores: miss vs the result, and miss vs the closing line. The closing
line is far less noisy, and 24h before tip most sportsbooks have not opened, so knowing where the line will land is the edge there.
Pass bar, set before testing: result miss down 0.02+ points with t -3 or better on 2026+2027 together, and lower in each season.
Usage: python models/cbb/tests/line_indicators.py   (about 1 minute)"""
import os, sys
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from concurrent.futures import ProcessPoolExecutor
from statistics import NormalDist
import numpy as np, pandas as pd
sys.path.insert(0, "models/cbb")
import ratings as R, v3 as V
SEASONS = (2024, 2025, 2026, 2027)


def daily(g, src, prior, lam, half_life, hca_pen=50.0):
    """Same answer as R.run(step=1), much faster: yesterday's sums are decayed instead of rebuilt. Returns (margin, total) for g."""
    teams = pd.Index(sorted(set(g.home_id) | set(g.away_id) | set(prior))); n = len(teams); P = 2 * n + 2
    pen, pr = np.full(P, float(lam)), np.zeros(P)
    for t, (o, d) in prior.items():
        k = teams.get_loc(t); pr[k], pr[n + k] = o, d
    pen[2 * n], pr[2 * n], pen[2 * n + 1], pr[2 * n + 1] = 1e-6, 71.0, hca_pen, 3.0

    def rows(x):
        hi, ai, m = teams.get_indexer(x.home_id), teams.get_indexer(x.away_id), len(x)
        X, r = np.zeros((2 * m, P)), np.arange(m)
        X[r, hi] = 1; X[r, n + ai] = -1; X[r, 2 * n + 1] = ~x.neutral.to_numpy(); X[m + r, ai] = 1; X[m + r, n + hi] = -1; X[:, 2 * n] = 1
        return X
    A, b, out = np.zeros((P, P)), np.zeros(P), []
    dec, by = 0.5 ** (1 / half_life), dict(list(src.groupby("day")))
    for day in pd.date_range(g.day.min(), g.day.max()):
        y = by.get(day - pd.Timedelta(days=1))
        if y is not None:
            X = rows(y); A += X.T @ X; b += X.T @ np.r_[y.home_score, y.away_score]
        A *= dec; b *= dec
        z = g[g.day == day]
        if len(z):
            p = rows(z) @ np.linalg.solve(A + np.diag(pen), b + pen * pr); m = len(z)
            out.append(pd.DataFrame({"m": p[:m] - p[m:], "t": p[:m] + p[m:]}, index=z.index))
    return pd.concat(out).reindex(g.index)


def season(s):
    g, prior = V.walk(s, s, V.tables())[1:]                    # luck-adjusted scores, preseason ratings
    g = g.reset_index(drop=True)
    l = pd.read_csv(f"data/cbb/lines_{s}.csv.gz").drop_duplicates("event_id").set_index("event_id")
    d = g[["day", "event_id", "home_id", "away_id", "neutral"]].assign(season=s)
    real = R.load(s).set_index("event_id")
    d["res"], d["res_t"] = d.event_id.map(real.home_score - real.away_score), d.event_id.map(real.home_score + real.away_score)
    for c in ("open", "close"):
        d[c], d[c + "_t"] = -d.event_id.map(l[c + "_spread"]), d.event_id.map(l[c + "_total"])
    imp = lambda o: np.where(o < 0, -o / (100 - o), 100 / (100 + o))
    H, A = imp(d.event_id.map(l.close_home_spread_odds)), imp(d.event_id.map(l.close_away_spread_odds))
    ju = pd.Series(28 * (H / (H + A) - .5), d.index).clip(-1.5, 1.5)   # 28 = 11.2 x sqrt(2 pi) points per unit of probability
    H, A = imp(d.event_id.map(l.close_home_ml)), imp(d.event_id.map(l.close_away_ml))
    ml = pd.Series([NormalDist().inv_cdf(min(max(p, .02), .98)) * 11.2 if p == p else np.nan for p in H / (H + A)], d.index)
    pts = lambda m, t: g.assign(home_score=(t + m) / 2, away_score=(t - m) / 2).dropna(subset=["home_score", "away_score"])
    M = V.MARKET
    fits = dict(own=daily(g, g, prior, **V.P), mkt=daily(g, pts(d.close, d.close_t), prior, **M),
                juice=daily(g, pts(d.close + ju, d.close_t), prior, **M), opn=daily(g, pts(d.open, d.open_t), prior, **M),
                fast=daily(g, pts(d.close, d.close_t), prior, lam=.3, half_life=8.0), slow=daily(g, pts(d.close, d.close_t), prior, lam=.3, half_life=90.0),
                heat=daily(g, g, prior, lam=5.0, half_life=25.0))
    if s == 2027:                                      # the fast fit must match the live one
        k = R.run(s, prior, carry=1.0, g=g, train=pts(d.close, d.close_t), step=1, **M)[0].reindex(g.index)
        q = g.day > g.day.min() + pd.Timedelta(days=1); print("fast vs live fit, largest gap:", (k.pred_margin - fits["mkt"].m)[q].abs().max().round(6))
    for k, v in fits.items():
        d[k], d[k + "_t"] = v.m, v.t
    d["ml_gap"] = ml - d.close
    for u, sg in (("", -1), ("_t", 1)):
        base = .684 * d.own + .413 * d.mkt if not u else .628 * d.own_t + .331 * d.mkt_t + 5.86
        d["ats" + u], d["mv" + u] = d["res" + u] - d["close" + u], d["close" + u] - d["open" + u]
        d["sur" + u], d["mis" + u] = d["close" + u] - base, (d["res" + u] - d["close" + u]).abs()
        for name, c, n in (("ats3", "ats", 3), ("ats10", "ats", 10), ("move3", "mv", 3), ("move10", "mv", 10), ("surprise1", "sur", 1), ("surprise3", "sur", 3), ("surprise8", "sur", 8)):
            d[name + u] = V.form(d, d[c + u], n, sg)
    d["mlgap5"], d["wild10"] = V.form(d, d.ml_gap, 5, -1), V.form(d, d.mis - 8.8, 10)
    d["fav_bias"] = np.sign(d.mkt) * (d.mkt.abs() - 12).clip(lower=0)
    d["wk"] = (d.day - d.day.min()).dt.days / 100
    d["neutral"] = d.neutral.astype(float)
    return d


BASE = {"": ["own", "mkt"], "_t": ["own_t", "mkt_t"]}
def tests(u):
    out = {k: [k + u] for k in ("ats3", "ats10", "move3", "move10", "surprise1", "surprise3", "surprise8", "fast", "slow", "heat", "opn")}
    out |= {"surprise1+3+8": [f"surprise{n}{u}" for n in (1, 3, 8)], "surprise+ats10": [f"surprise{n}{u}" for n in (1, 3, 8)] + ["ats10" + u], "season_weighting": ["own_wk", "mkt_wk"] if not u else ["own_t_wk", "mkt_t_wk", "wk"]}
    return out | ({"juice": ["juice"], "ml_vs_spread5": ["mlgap5"], "big_favorite": ["fav_bias"], "neutral_site": ["neu_mkt"]} if not u
                  else {"mismatch": ["abs_mkt"], "wild_teams": ["wild10"], "neutral_site": ["neutral"], "margin_gap": ["abs_gap"]})


def load():
    with ProcessPoolExecutor(4) as ex:
        d = pd.concat(list(ex.map(season, SEASONS)), ignore_index=True)
    for c in ("own", "mkt", "own_t", "mkt_t"):
        d[c + "_wk"] = d[c] * np.exp(-3 * d.wk)
    d["neu_mkt"], d["abs_mkt"], d["abs_gap"] = d.neutral * d.mkt, d.mkt.abs(), (d.own - d.mkt).abs()
    return d


def predict(d, cols, y):
    """Least squares on 2024-25 with a constant only for totals; predictions for every row."""
    X = d[cols].to_numpy(float)
    if y.endswith("_t"): X = np.c_[X, np.ones(len(X))]
    k = (d.season <= 2025) & d[y].notna() & np.isfinite(X).all(axis=1)
    w = np.linalg.lstsq(X[k], d[y][k], rcond=None)[0]
    return pd.Series(X @ w, d.index), w


if __name__ == "__main__":
    d = load(); rows = []
    for u in ("", "_t"):
        z = d.dropna(subset=["close" + u, "open" + u, "res" + u, "own" + u, "mkt" + u]); te = z.season >= 2026
        for y in ("res", "close"):
            b = predict(z, BASE[u], y + u)[0]
            for name, add in tests(u).items():
                p, w = predict(z, BASE[u] + add, y + u)
                g = {k: ((z[k + u] - p).abs() - (z[k + u] - b).abs()) for k in ("res", "close")}
                t = lambda x: x.mean() / x.std() * len(x) ** .5
                r = g["res"][te]; c = g["close"][te]; s = z.season[te]
                rows.append(dict(kind="total" if u else "spread", fit_on=y, name=name, w=round(w[2], 3), res26=r[s == 2026].mean(), res27=r[s == 2027].mean(), t_res=t(r), close26=c[s == 2026].mean(), close27=c[s == 2027].mean(), t_close=t(c)))
            print("spread" if not u else "total", "fit on", y, "| n", int(te.sum()), "| base miss vs result", round((z["res" + u] - b)[te].abs().mean(), 3), "| vs close", round((z["close" + u] - b)[te].abs().mean(), 3))
    r = pd.DataFrame(rows)
    r["PASS"] = (r.t_res <= -3) & (r[["res26", "res27"]].max(axis=1) < 0) & (r[["res26", "res27"]].mean(axis=1) <= -.02)
    r["close_better"] = (r.t_close <= -3) & (r[["close26", "close27"]].max(axis=1) < 0)
    print(r.PASS.sum(), "of", len(r), "pass")
    print(r[r.fit_on == "res"].sort_values("t_res").round(3).head(4).to_string(index=False))
    print(r[r.fit_on == "close"].sort_values("t_close").round(3).head(4).to_string(index=False))
