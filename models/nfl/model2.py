"""Upgrades tested one at a time on top of v1 (qb_model.py):
 #1 EPA target: fit team ratings on a blend of points and offensive EPA per game (w = EPA weight)
 #2 expected QB: predict with the QB expected before the game (starters_pit.py) instead of the actual starter.
Training rows always use the actual starters of past games (known by then)."""
import sys, numpy as np, pandas as pd, qb_model as M
M.K_SHRINK, M.P0, M.QB_HL = 150.0, -0.15, 365.0
g = pd.read_csv("data/games_qbv.csv", parse_dates=["gameday"])
tg = pd.read_csv("data/team_games.csv")
ep = tg.set_index(["game_id", "posteam"]).epa
g["home_epa"] = [ep.get((a, b), np.nan) for a, b in zip(g.game_id, g.home_team)]
g["away_epa"] = [ep.get((a, b), np.nan) for a, b in zip(g.game_id, g.away_team)]
ex = pd.read_csv("data/expected_qb.csv"); g = g.merge(ex, on="game_id", how="left")
_, qb = M.load()
tmp = g[["game_id", "gameday", "home_qb_exp", "away_qb_exp"]].rename(columns={"home_qb_exp": "home_qb_id", "away_qb_exp": "away_qb_id"}).copy()
tmp = M.qb_values(tmp, qb); g["home_qbv_exp"], g["away_qbv_exp"] = tmp.home_qbv.values, tmp.away_qbv.values
def walk(w_epa=0.0, exp_qb=False, lam=3.0, hl=250.0, start=2014):
    done = g[g.result.notna()].sort_values("gameday").copy()
    lg = done.home_score.mean() * 0 + 21.5
    for s in ("home", "away"):
        base = done[f"{s}_epa"].fillna(done[f"{s}_score"] - lg) + lg
        done[f"{s}_y"] = (1 - w_epa) * done[f"{s}_score"] + w_epa * base
    out = []
    for (s, wk), te in done[done.season >= start].groupby(["season", "week"], sort=True):
        day = te.gameday.min()
        tr = done[(done.gameday < day) & (done.gameday >= day - pd.Timedelta(days=3 * 365))].copy()
        tr["home_score"], tr["away_score"] = tr.home_y, tr.away_y
        mdl = M.fit(tr, day, True, lam, hl)
        te = te.copy()
        if exp_qb: te["home_qbv"], te["away_qbv"] = te.home_qbv_exp, te.away_qbv_exp
        te["pred_margin"], te["pred_total"], te["beta"] = M.predict(te, mdl, True)
        out.append(te)
    return pd.concat(out)
def score(d):
    mae = lambda x: np.mean(np.abs(x))
    a, b = d[d.season <= 2019], d[d.season >= 2020]
    e = b.pred_margin - b.spread_line; m = abs(e) >= 2; r = ((b.result - b.spread_line)[m] * np.sign(e[m])); r = r[r != 0]
    return {"MAE 2014-19": round(mae(a.result - a.pred_margin), 3), "MAE 2020-26": round(mae(b.result - b.pred_margin), 3),
            "close MAE 2020-26": round(mae(b.result - b.spread_line), 3), "ATS vs close 2020-26 (diff>=2)": f"{np.mean(r > 0):.3f} (n={len(r)})"}
if __name__ == "__main__":
    rows = []
    for lab, kw in [("v1 (points, actual QB)", {}), ("#1 EPA 50%", {"w_epa": 0.5}), ("#1 EPA 75%", {"w_epa": 0.75}), ("#1 EPA 100%", {"w_epa": 1.0}),
                    ("#2 expected QB", {"exp_qb": True}), ("#1 EPA 50% + #2", {"w_epa": 0.5, "exp_qb": True}), ("#1 EPA 75% + #2", {"w_epa": 0.75, "exp_qb": True})]:
        d = walk(**kw); d.to_csv(f"data/preds2_{lab.split(' (')[0].replace(' ', '_').replace('#', '').replace('%', '').replace('+', 'plus')}.csv", index=False)
        rows.append({"variant": lab, **score(d)})
    print(pd.DataFrame(rows).to_string(index=False))
