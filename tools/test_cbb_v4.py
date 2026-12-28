"""Checks for models/cbb/v4.py on made-up data: ratings, hindsight, the weights. No network."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "cbb"))
import v4, numpy as np, pandas as pd
rng = np.random.default_rng(0); n = 400
h = rng.integers(0, 8, n); a = (h + rng.integers(1, 8, n)) % 8
g = pd.DataFrame({"home_id": h, "away_id": a, "neutral": rng.random(n) < .3, "day": pd.Timestamp("2026-11-03") + pd.to_timedelta(np.sort(rng.integers(0, 60, n)), "D")})
off, de = rng.normal(0, 5, 8), rng.normal(0, 5, 8); hc = np.where(g.neutral, 0, 1.5)
g["home_score"], g["away_score"] = 71 + off[h] - de[a] + hc, 71 + off[a] - de[h] - hc

# noise-free scores: the last week is predicted almost exactly, home edge included
y = v4.points(g); out, end = v4.rate(g, y, {}, 71.0, .01, 1e6, 3.0, .01); late = (g.day >= g.day.max() - pd.Timedelta(days=7)).to_numpy()
assert abs(out - y)[late].max() < .1, abs(out - y)[late].max()

# no hindsight: changing a day's results, or blanking them, never moves that day's or earlier predictions, but does move later ones
cut = pd.Timestamp("2026-12-01"); y2 = y.copy(); y2[g.day >= cut] += [[30], [-30]]; y3 = y.copy(); y3[g.day >= cut] = np.nan
for z in (y2, y3): assert abs(v4.rate(g, z, {}, 71.0, .01, 1e6, 3.0, .01)[0] - out)[g.day <= cut].max() < 1e-9
assert abs(v4.rate(g, y2, {}, 71.0, .01, 1e6, 3.0, .01)[0] - out)[g.day > cut].max() > 5

# weights: a line that is exactly md + 2 x edge is learned, a few wild lines don't steer it, blank lines are skipped
d = pd.DataFrame({f"{c}_{s}": rng.normal(0, 5, 500) for c in v4.COLS for s in "mt"}).assign(games=rng.integers(0, 30, 500))
for s in "mt": d["close_" + s] = 1 + d["md_" + s] + 2 * d["edge_" + s]
truth = d.close_m.copy(); d.loc[:9, "close_m"] += 60; d.loc[10:20, "close_m"] = np.nan
assert abs(v4.price(d, v4.learn(d))[0] - truth).max() < .75
print("cbb v4 ok")
