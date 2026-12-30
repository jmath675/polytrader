"""Checks for models/nfl/props.py and totals.py on made-up data: averages and absences use earlier games only, chances, who is expected to play. No network."""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "nfl"))
import props as P, totals as T

x = pd.DataFrame(dict(player_id=["a"] * 3 + ["b"], v=[10.0, 20.0, 99.0, 5.0]))
m = P.past(x, "player_id", "v", 1000, 1, 0.0)   # near-equal weights, prior worth one game of 0
assert np.allclose(m, [0, 5, 10, 0], atol=0.02), m.tolist()   # a game never sees its own number

# receiver b plays game 1, misses game 2, returns in game 3
rows = [("1", "a"), ("1", "b"), ("2", "a"), ("3", "a"), ("3", "b")]
d = pd.DataFrame([dict(game_id=g, season=2025, team="H", player_id=p) for g, p in rows])
out, back, share = P.absences(d, np.array([6.0, 4.0, 6.0, 6.0, 4.0]))
assert out.tolist() == [0, 0, 4, 0, 0] and back.tolist() == [0, 0, 0, 4, 4] and share[0] == 0.6, (out, back)

rng = np.random.default_rng(0)
f = pd.DataFrame({k: rng.uniform(20, 80, 6000) if k in ("long", "recent") else np.zeros(6000) for k in P.FEATS})
model = P.Model(f, f.long.values * rng.exponential(1, 6000))
mu = model.mean(f)
assert abs(np.corrcoef(mu, f.long)[0, 1]) > 0.98
p = model.chance(np.array([50.0, 50.0, 70.0]), np.array([30.0, 60.0, 60.0]))
assert p[0] > p[1] < p[2] and abs(p[0] - np.exp(-30 / 50)) < 0.05, p

d = pd.DataFrame([dict(player_id=i, player_display_name=i, position=q, season=2025, week=w, team="H") for i, q, w in
                  (("w1", "WR", 5), ("w2", "WR", 5), ("w3", "WR", 2), ("q1", "QB", 5), ("q2", "QB", 5), ("x", "WR", 4), ("w1", "WR", 4))])
up = pd.DataFrame([dict(season=2025, week=6, home_team="H", away_team="A", home_exp="q2", away_exp="z")])
inj = pd.DataFrame([dict(season=2025, week=6, gsis_id="w2", report_status="Out"), dict(season=2025, week=6, gsis_id="x", report_status="Questionable")])
ir = pd.DataFrame([dict(season=2025, week=5, gsis_id="w1")])   # off injured reserve by week 6
assert set(P.expected(d, None, up, ir, inj).player_id) == {"w1", "x", "q2"}

g = pd.DataFrame(dict(avg=44.0, epa_sum=[0.0, 0.1, 0.0], qb_exp_sum=0.0, mph=[0.0, 0.0, 20.0]))
t = T.final(g)
assert t[1] > t[0] > t[2]   # good offenses raise the total, wind lowers it
print("ok")
