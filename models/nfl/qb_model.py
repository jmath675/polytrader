"""NFL v1: team ratings (QB removed) + starting-QB value. Walk-forward by week; only past games used.
pts_team = mu + hca*home + off_team - def_opp + beta*QB_team
QB_team = starter's point-in-time EPA/dropback above league average (shrunk toward replacement level) x DB_PER_GAME.
Variant 'team' drops the QB term (team-only baseline)."""
import sys, numpy as np, pandas as pd
DB_PER_GAME, K_SHRINK, P0, QB_HL = 36.0, 150.0, -0.15, 365.0  # K, P0 picked on 2014-2019 only
def load():
    g = pd.read_csv("raw/games.csv", parse_dates=["gameday"])
    g = g[g.season >= 2012].copy()
    qb = pd.read_csv("data/qb_dropbacks.csv")
    qb = qb.merge(g[["game_id", "gameday"]], on="game_id")
    lg = qb.groupby("season").apply(lambda d: d.epa.sum() / d.dropbacks.sum())
    qb["rel"] = qb.epa - qb.dropbacks * qb.season.map(lg)
    return g, qb
def qb_values(g, qb):
    """Point-in-time value (EPA/dropback vs league) for each game's listed starters, using dropbacks strictly before gameday."""
    hist = {k: d.sort_values("gameday") for k, d in qb.groupby("id")}
    out = {}
    for side in ("home", "away"):
        vals = []
        for gid, day, q in zip(g.game_id, g.gameday, g[f"{side}_qb_id"]):
            h = hist.get(q)
            if h is None or pd.isna(q): vals.append(P0); continue
            h = h[h.gameday < day]
            if h.empty: vals.append(P0); continue
            w = 0.5 ** ((day - h.gameday).dt.days.values / QB_HL)
            vals.append((np.sum(w * h.rel) + K_SHRINK * P0) / (np.sum(w * h.dropbacks) + K_SHRINK))
        out[side] = np.array(vals)
    g["home_qbv"], g["away_qbv"] = out["home"], out["away"]
    return g
def fit(tr, asof, use_qb, lam, hl):
    teams = pd.Index(sorted(set(tr.home_team) | set(tr.away_team))); n = len(teams)
    P = 2 * n + 3  # off, def, mu, hca, beta
    m = len(tr); r = np.arange(m); hi, ai = teams.get_indexer(tr.home_team), teams.get_indexer(tr.away_team)
    X = np.zeros((2 * m, P)); y = np.r_[tr.home_score, tr.away_score].astype(float)
    X[r, hi] = 1; X[r, n + ai] = -1; X[r, 2 * n] = 1; X[r, 2 * n + 1] = (tr.location == "Home")
    X[m + r, ai] = 1; X[m + r, n + hi] = -1; X[m + r, 2 * n] = 1; X[m + r, 2 * n + 1] = -(tr.location == "Home") * 0  # hca on home rows only
    if use_qb:
        X[r, 2 * n + 2] = tr.home_qbv * DB_PER_GAME; X[m + r, 2 * n + 2] = tr.away_qbv * DB_PER_GAME
    w = 0.5 ** ((asof - tr.gameday).dt.days.values / hl); W = np.r_[w, w]
    pen = np.full(P, lam); pen[2 * n:] = 1e-6
    if not use_qb: pen[2 * n + 2] = 1e6
    beta = np.linalg.solve(X.T @ (X * W[:, None]) + np.diag(pen), X.T @ (W * y))
    return teams, beta, n
def predict(te, mdl, use_qb):
    teams, b, n = mdl
    hi, ai = teams.get_indexer(te.home_team), teams.get_indexer(te.away_team)
    q = b[2 * n + 2] if use_qb else 0.0
    ph = b[2 * n] + b[2 * n + 1] * (te.location == "Home") + b[hi] - b[n + ai] + q * te.home_qbv * DB_PER_GAME
    pa = b[2 * n] + b[ai] - b[n + hi] + q * te.away_qbv * DB_PER_GAME
    return (ph - pa).values, (ph + pa).values, q
def walk(g, use_qb, lam=3.0, hl=250.0, start=2014):
    done = g[g.result.notna()].sort_values("gameday")
    out = []
    for (s, wk), te in done[done.season >= start].groupby(["season", "week"], sort=True):
        day = te.gameday.min()
        tr = done[(done.gameday < day) & (done.gameday >= day - pd.Timedelta(days=3 * 365))]
        mdl = fit(tr, day, use_qb, lam, hl)
        te = te.copy(); te["pred_margin"], te["pred_total"], te["beta"] = predict(te, mdl, use_qb)
        out.append(te)
    return pd.concat(out)
def report(d, label):
    mae = lambda x: np.mean(np.abs(x))
    e = d.pred_margin - d.spread_line; res = (d.result - d.spread_line) * np.sign(e); res = res[res != 0]
    big = abs(e) >= 3; rb = ((d.result - d.spread_line) * np.sign(e))[big]; rb = rb[rb != 0]
    return {"model": label, "games": len(d), "MAE_model": round(mae(d.result - d.pred_margin), 2), "MAE_close": round(mae(d.result - d.spread_line), 2),
            "mean_abs_diff_vs_close": round(mae(e), 2), "ATS_all": round(np.mean(res > 0), 3), "ATS_diff3+": round(np.mean(rb > 0), 3), "n_diff3+": len(rb),
            "beta": round(d.beta.mean(), 2)}
if __name__ == "__main__":
    g, qb = load(); g = qb_values(g, qb)
    g.to_csv("data/games_qbv.csv", index=False)
    rows = []
    for use_qb, lab in ((False, "team only"), (True, "team + QB")):
        d = walk(g, use_qb); d.to_csv(f"data/preds_{'qb' if use_qb else 'team'}.csv", index=False)
        for per, sub in (("2014-2019", d[d.season <= 2019]), ("2020-2026", d[d.season >= 2020])):
            rows.append({"period": per, **report(sub, lab)})
    print(pd.DataFrame(rows).to_string(index=False))
