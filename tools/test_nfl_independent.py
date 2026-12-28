"""Checks for models/nfl/independent.py on made-up games: signs, no look-ahead, betting lines ignored. No network."""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "nfl"))
import independent as I

rng, T = np.random.default_rng(0), list("ABCDEFGH")
rows = []
for k in range(400):
    h, a = rng.choice(8, 2, replace=False); q = float(rng.normal(0, 3))
    rows.append(dict(season=2025, gameday=pd.Timestamp("2025-01-01") + pd.Timedelta(days=k), home_team=T[h], away_team=T[a], location="Home",
                     qb_act=q, result=2 + h - a + q, spread_line=0.0))
g, asof, s = pd.DataFrame(rows), pd.Timestamp("2025-12-01"), dict(I.SET, lam=0.001)
teams, b = I.fit(g, asof, 2025, **s)
def line(**kw):
    d = pd.DataFrame([{**dict(home_team="H", away_team="A", location="Home", qb_exp=0.0), **kw}])
    return round(float((I.matrix(d, "qb_exp", teams) @ b)[0]), 1)
assert line() == 9.0 and line(home_team="A", away_team="H") == -5.0, line()   # 7 points better, 2 home field
assert line(location="Neutral") == 7.0 and line(qb_exp=3.0) == 12.0
late = g.copy(); late.loc[late.gameday >= asof, "result"] = 99
assert np.allclose(I.fit(late, asof, 2025, **s)[1], b)                         # later games can't leak in
assert np.allclose(I.fit(g.assign(spread_line=50.0), asof, 2025, **s)[1], b)   # nor can betting lines
one = pd.DataFrame([dict(base=3.0, out=1.0, rest=0.0, lock=0.0), dict(base=3.0, out=0.0, rest=7.0, lock=0.0), dict(base=3.0, out=0.0, rest=0.0, lock=1.0)])
x = I.final(one).values
assert x[0] < 3 and x[1] > 3 and x[2] < 3                                      # injuries and a locked seed hurt, rest helps
print("ok")
