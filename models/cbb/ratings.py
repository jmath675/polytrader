"""Baseline CBB rating model: ridge regression on points with offense/defense split, home court and time decay.
pts_home = mu + hca*(not neutral) + off_home - def_away ; pts_away = mu + off_away - def_home
Ratings shrink toward a prior = last season's end-of-season ratings x carry (0 for new teams).
Walk-forward: refit every `step` days using only games before that date; predict the next block.
Output: data/cbb/preds_<season>.csv with predicted margin and total for every game."""
import gzip, sys, numpy as np, pandas as pd
D = "data/cbb"
def finals(season):
    g = pd.read_csv(f"{D}/espn_games_{season}.csv.gz", parse_dates=["date"])
    g = g[g.status == "STATUS_FINAL"].dropna(subset=["home_score", "away_score"]).copy()
    g["neutral"] = g.neutral.astype(str).eq("True")
    g["day"] = (g.date - pd.Timedelta(hours=10)).dt.floor("D")  # US local game day
    return g
def load(season):
    g = finals(season)
    # keep D1 vs D1: non-D1 opponents show up only once or twice a season
    cnt = pd.concat([g.home_id, g.away_id]).value_counts()
    if cnt.max() >= 10: d1 = set(cnt[cnt >= min(10, max(3, cnt.max() // 3))].index)  # in-progress season: lower bar
    else: d1 = set((k := load(season - 1)).home_id) | set(k.away_id)  # first weeks: too few games to tell, so last season's teams
    g = g[g.home_id.isin(d1) & g.away_id.isin(d1)]
    return g.sort_values("date").reset_index(drop=True)
def fit(g, asof, prior, lam=4.0, half_life=40.0, hca0=3.0, hca_pen=50.0):
    teams = pd.Index(sorted(set(g.home_id) | set(g.away_id) | set(prior)))
    n = len(teams); P = 2 * n + 2  # off, def, mu, hca
    hi, ai = teams.get_indexer(g.home_id), teams.get_indexer(g.away_id)
    age = (asof - g.day).dt.days.values
    w = 0.5 ** (age / half_life)
    m = len(g); rows = np.arange(m)
    X = np.zeros((2 * m, P)); y = np.r_[g.home_score.values, g.away_score.values].astype(float)
    X[rows, hi] = 1; X[rows, n + ai] = -1; X[rows, 2 * n] = 1; X[rows, 2 * n + 1] = (~g.neutral.values)
    X[m + rows, ai] = 1; X[m + rows, n + hi] = -1; X[m + rows, 2 * n] = 1
    W = np.r_[w, w]
    pr = np.zeros(P); pen = np.full(P, float(lam))
    for t, (o, d) in prior.items():
        k = teams.get_loc(t); pr[k], pr[n + k] = o, d
    pen[2 * n] = 1e-6; pr[2 * n] = 71.0; pr[2 * n + 1] = hca0; pen[2 * n + 1] = hca_pen  # mu prior 71 pts matters only with no games yet
    A = X.T @ (X * W[:, None]) + np.diag(pen)
    b = X.T @ (W * y) + pen * pr
    beta = np.linalg.solve(A, b)
    return teams, beta[:n], beta[n:2 * n], beta[2 * n], beta[2 * n + 1]
def predict(g, model):
    teams, off, de, mu, hca = model
    hi, ai = teams.get_indexer(g.home_id), teams.get_indexer(g.away_id)
    oh = np.where(hi >= 0, off[hi], 0); dh = np.where(hi >= 0, de[hi], 0)
    oa = np.where(ai >= 0, off[ai], 0); da = np.where(ai >= 0, de[ai], 0)
    ph = mu + hca * (~g.neutral.values) + oh - da; pa = mu + oa - dh
    return ph - pa, ph + pa
def run(season, prior=None, carry=0.6, step=7, g=None, train=None, **kw):
    """train = games to fit on, if not the ones being predicted (v3 fits on closing lines)."""
    g = load(season) if g is None else g; src = g if train is None else train
    prior = {t: (o * carry, d * carry) for t, (o, d) in (prior or {}).items()}
    if g.empty: return g.assign(pred_margin=np.nan, pred_total=np.nan), prior  # before the season's first result
    days = pd.date_range(g.day.min() + pd.Timedelta(days=step), g.day.max() + pd.Timedelta(days=step), freq=f"{step}D")
    out = []
    first = g[g.day < days[0]].copy(); first["pred_margin"], first["pred_total"] = predict(first, fit(g.iloc[:0], days[0], prior, **kw)) if prior else (np.nan, np.nan)
    out.append(first)
    for a, b in zip(days[:-1], days[1:]):
        past, test = src[src.day < a], g[(g.day >= a) & (g.day < b)].copy()
        if test.empty: continue
        mdl = fit(past, a, prior, **kw)
        test["pred_margin"], test["pred_total"] = predict(test, mdl)
        test["hca"] = mdl[4]
        out.append(test)
    res = pd.concat(out)
    final = fit(src, g.day.max() + pd.Timedelta(days=1), prior, **kw)
    end = {t: (o, d) for t, o, d in zip(final[0], final[1], final[2])}
    return res, end
if __name__ == "__main__":
    seasons = [int(s) for s in sys.argv[1:]] or list(range(2019, 2028))
    prior = None
    for s in seasons:
        res, prior = run(s, prior)
        res["margin"] = res.home_score - res.away_score; res["total"] = res.home_score + res.away_score
        res.to_csv(f"{D}/preds_{s}.csv.gz", index=False)
        e = res.dropna(subset=["pred_margin"]); late = e[e.day >= e.day.min() + pd.Timedelta(days=30)]
        print(s, f"games {len(e)}  margin MAE {np.mean(abs(late.margin - late.pred_margin)):.2f}  RMSE {np.sqrt(np.mean((late.margin - late.pred_margin)**2)):.2f}"
              f"  total MAE {np.mean(abs(late.total - late.pred_total)):.2f}  hca {e.hca.dropna().iloc[-1]:.2f}  (games after first 30 days)")
