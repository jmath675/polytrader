"""Checks for models/cbb/paper.py: same chance as v4.py, only numbers saved before the bet's hour count, both seats alike. No network."""
import os, sys
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path[:0] = ["models", "models/cbb"]
import numpy as np, pandas as pd, paper as Q, v4
W = {"sure_m": [.05, .04, .03, .01], "sure_t": [.03, .02, .02, .01]}
r = pd.DataFrame({"event_id": [1, 1], "tip": "2027-01-10T00:00:00Z", "home": "A", "away": "B", "home_name": "Alpha Bears", "away_name": "Beta Cats", "games": 12, "first_m": [6.0, 1.0], "ours_m": [7.0, 1.0], "first_t": 150.0, "ours_t": 152.0, "made": ["2027-01-08T12:00:00Z", "2027-01-09T03:00:00Z"]})
v4.price = lambda d, w, nudge=True: [d.ours_m.to_numpy(), d.ours_t.to_numpy()] if nudge else [d.first_m.to_numpy(), d.first_t.to_numpy()]
for a, line in (("m", 2.0), ("t", 145.0)): assert np.allclose(Q.chance(r, pd.Series([line] * 2), W, a), v4.chance(r.assign(**{"open_" + a: line}), W, a))
mk = lambda t1, t2, l, s, won: pd.DataFrame({"event": ["g"], "tip": ["2027-01-10T00:00:00Z"], "team1": [t1], "team2": [t2], "slug": ["x"], "type": ["full_game_winner"], "line": [np.nan], "won": [won], "l_24": [l], "s_24": [s], "l_12": [l], "s_12": [s]})
a, b = Q.find(mk("Alpha Bears", "Beta Cats", 55, 47, 1), r, W), Q.find(mk("Beta Cats", "Alpha Bears", 47, 55, 0), r, W)
assert len(a) == len(b) == 1 and a.long.iloc[0] and not b.long.iloc[0] and abs(a.ev.iloc[0] - b.ev.iloc[0]) < 1e-9 and a.pay.iloc[0] == b.pay.iloc[0] == 100      # the 12h-old number (6), not the one made after the bet's hour (1)
assert str(a.made.iloc[0]).startswith("2027-01-08") and len(Q.find(mk("Alpha Bears", "Beta Cats", 55, 47, 1), r.assign(made="2027-01-09T00:00:01Z"), W)) == 0
assert Q.find(mk("Alpha Bears", "Beta Cats", 55, 47, 1).assign(tip="2026-12-20T00:00:00Z"), r, W).empty
print("ok, CBB paper test")
