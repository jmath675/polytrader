"""QB-change check: on games where a team's starter differs from its previous game's starter,
does the model's QB swap match how the market priced it, and does disagreement predict results?"""
import numpy as np, pandas as pd
t = pd.read_csv("data/preds_team.csv", parse_dates=["gameday"]); q = pd.read_csv("data/preds_qb.csv")
d = t.merge(q[["game_id", "pred_margin"]].rename(columns={"pred_margin": "pred_qb"}), on="game_id")
g = pd.read_csv("raw/games.csv", parse_dates=["gameday"]).sort_values("gameday")
long = pd.concat([g[["game_id", "gameday", "season", "home_team", "home_qb_id"]].rename(columns={"home_team": "team", "home_qb_id": "qb"}),
                  g[["game_id", "gameday", "season", "away_team", "away_qb_id"]].rename(columns={"away_team": "team", "away_qb_id": "qb"})]).sort_values("gameday")
long["prev_qb"] = long.groupby("team").qb.shift()
long["prev_season"] = long.groupby("team").season.shift()
chg = long[(long.qb != long.prev_qb) & long.prev_qb.notna() & (long.season == long.prev_season)]
d["qb_change"] = d.game_id.isin(chg.game_id)
c = d[d.qb_change].copy()
c["model_qb_adj"] = c.pred_qb - c.pred_margin          # what the QB term adds vs team-only
c["market_adj"] = c.spread_line - c.pred_margin         # what the market priced beyond the team-only model
slope = np.polyfit(c.model_qb_adj, c.market_adj, 1)[0]
print(f"in-season QB-change games: {len(c)} of {len(d)}")
print(f"market adj vs model QB adj: slope {slope:.2f}, corr {np.corrcoef(c.model_qb_adj, c.market_adj)[0,1]:.2f}")
mae = lambda x: np.mean(np.abs(x))
print(f"MAE on QB-change games: team-only {mae(c.result - c.pred_margin):.2f}, team+QB {mae(c.result - c.pred_qb):.2f}, close {mae(c.result - c.spread_line):.2f}")
for thr in (0, 1.5, 3):
    e = c.pred_qb - c.spread_line; s = c[abs(e) >= thr]; e = e[abs(e) >= thr]
    r = (s.result - s.spread_line) * np.sign(e); r = r[r != 0]
    print(f"  ATS vs close, |model-close| >= {thr}: n {len(r)}, win {np.mean(r > 0):.3f}")
c.to_csv("data/qb_change_games.csv", index=False)
