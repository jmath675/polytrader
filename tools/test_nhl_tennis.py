"""Checks for models/nhl and models/tennis: prices, no hindsight, both seats treated alike. Uses saved data, no network."""
import os, sys, importlib.util
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path[:0] = ["models/nhl", "models/cbb"]
import numpy as np, pandas as pd
np.seterr(all="ignore")
def load(n, p): s = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(s); sys.modules[n] = m; s.loader.exec_module(m); return m
H, T = load("nhl_model", "models/nhl/model.py"), load("tennis_model", "models/tennis/model.py")
assert abs(H.N.prob(-150) - .6) < 1e-9 and abs(H.N.prob(200) - 1 / 3) < 1e-9 and abs(H.N.pay(-200) - .5) < 1e-9 and abs(H.N.fair(-110, -110) - .5) < 1e-9

# NHL: scrambling every result and line from a day on never moves that day's or earlier inputs
G = H.games(); a = H.features(G, 2014); cut = pd.Timestamp("2014-01-15"); G2 = G.copy(); k = G2.day >= cut; rng = np.random.default_rng(0)
for c in ("hg", "ag", "fg_h", "fg_a", "hx", "ax", "close_m", "close_t"): G2.loc[k, c] = rng.permutation(G2.loc[k, c].to_numpy())
b = H.features(G2, 2014); F = [f"{c}_{x}" for c in H.COLS for x in "mt"]
assert abs(a[F] - b[F])[a.day <= cut].max().max() < 1e-9 < .01 < abs(a[F] - b[F])[a.day > cut].max().max()
# betting home at +100 when we say 60% earns 20c per $1, and a push returns the stake
d = a[a.close_m.notna()].head(3).assign(open_ml_h=100, open_ml_a=-120, real_m=[1, -1, 0]); H.inputs = lambda *x: np.zeros((3, 1)); f = H.N.fair(100, -120)
o = H.picks(d, {"m_open": [0.0, float(np.log(1.5) - np.log(f / (1 - f)))]}, "m", "open"); assert abs(o.ev - .2).max() < 1e-9 and list(o.roi) == [1, -1, 0]

# tennis: later matches never change earlier inputs; player 1 and player 2 are interchangeable; bigger handicaps are easier to cover
m = T.with_pinnacle(T.matches()); m["extra"] = m.extra.astype(bool); m = m[m.day.dt.year.between(2005, 2012)].reset_index(drop=True); x = T.table(m.copy()); m2 = m.copy(); k = m2.day >= "2012-03-01"; m2.loc[k, "margin"] = rng.permutation(m2.loc[k, "margin"]); m2.loc[k, "won"] = 1 - m2.loc[k, "won"]; y = T.table(m2)
C = ["elo", "dom", "tight", "long"]; assert abs(x[C] - y[C])[~k | (m.day == "2012-03-01")].max().max() < 1e-9 < .01 < abs(x[C] - y[C])[k].max().max()
x.attrs = {}; W = T.learn(x); q = x[x.q.notna()].head(500); p = np.column_stack([T.cover(q, W, L) for L in T.LINES])
assert abs(T.cover(T.mirror(q), W, 4.5) - (1 - T.cover(q, W, -4.5))).max() < 1e-9 and (np.diff(p.mean(0)) > 0).all()
# Polymarket matches: flipping a match's own result never moves its own ratings (US night matches carry the next day's UTC date)
r = T.with_pinnacle(T.matches()); k = r.day.between("2026-08-10", "2026-08-13"); ev = pd.read_csv("data/tennis/us_prices.csv.gz", usecols=["event", "start"]).drop_duplicates(); s1, w1 = T.prices(r); e = s1.drop_duplicates("event").set_index("event")
night = w1[(w1.start.str[11:13] < "06") & w1.start.str[:10].between("2026-08-11", "2026-08-14")].iloc[0]; same = k & (((r.p1 == night.p1) & (r.p2 == night.p2)) | ((r.p1 == night.p2) & (r.p2 == night.p1))); assert same.sum() == 1
r2 = r.copy(); r2.loc[same, "won"] = 1 - r2.loc[same, "won"]; e2 = T.prices(r2)[0].drop_duplicates("event").set_index("event"); assert abs(e.elo[night.name] - e2.elo[night.name]) < 1e-9 and e.surf.isin(list("HCG")).all()
print("nhl and tennis ok")
