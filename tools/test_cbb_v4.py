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

# weights: a line that is exactly md + 2 x edge is learned and a few wild lines don't steer it; then results that run 1 x edge past the line move it by that much
d = pd.DataFrame({f"{c}_{s}": rng.normal(0, 5, 20000) for c in v4.COLS for s in "mt"}).assign(games=rng.integers(0, 30, 20000), b2b=0.0, tz_m=rng.normal(0, 1, 20000), week_t=rng.normal(8, 4, 20000), ast_m=rng.normal(0, 3, 20000))
for s in "mt": d["close_" + s] = 1 + d["md_" + s] + 2 * d["edge_" + s]
truth = d.close_m.copy(); d.loc[:9, "close_m"] += 60; d.loc[10:20, "close_m"] = np.nan
v4.finals = lambda x: ((truth + d.edge_m + rng.normal(0, 3, len(d)))[x.index], d.close_t[x.index])
W = v4.learn(d)
assert abs(v4.price(d, W, nudge=False)[0] - truth).max() < .75 and abs(v4.price(d, W)[0] - truth - d.edge_m).mean() < .5

# roster: a player whose first game was the team's 6th or later isn't counted; first appearance is per team, in day order
b = pd.DataFrame([(e, 1, 10) for e in range(1, 8)] + [(6, 1, 11), (5, 1, 12), (1, 2, 11)], columns=["event_id", "team_id", "athlete_id"])
f = v4.first_games(b, {e: pd.Timestamp("2026-11-01") + pd.Timedelta(days=e) for e in range(1, 8)}).set_index(["team_id", "athlete_id"])["first"]
assert f.to_dict() == {(1, 10): 1, (1, 11): 6, (1, 12): 5, (2, 11): 1}, f

# chance of winning at the opener: bigger gaps win more, swapping sides mirrors it, a typo line gives none
d["season"] = rng.choice([1, 2, 3], len(d)); d["open_m"], d["open_t"] = truth - rng.normal(0, 2, len(d)), d.close_t - rng.normal(0, 2, len(d)); d["real_m"], d["real_t"] = truth + d.edge_m + rng.normal(0, 11, len(d)), d.close_t + rng.normal(0, 11, len(d))
W.update(v4.learn_sure(d)); p = v4.chance(d, W, "m"); gap = v4.price(d, W)[0] - d.open_m; k = np.isfinite(p)
assert (k == (abs(gap) <= v4.TYPO["m"])).all() and np.corrcoef(p[k], gap[k])[0, 1] > .9 and p[(gap > 3) & k].mean() > .56 > .44 > p[(gap < -3) & k].mean()
print("cbb v4 ok")
