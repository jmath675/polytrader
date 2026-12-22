"""Streak features must use earlier games only: changing a game's own stats or later ones can't move its form."""
import sys
sys.path.insert(0, "models/nfl/tests")
import numpy as np, pandas as pd
import nfl_streaks as S

d = pd.DataFrame({"team": "A", "season": [2024] * 6 + [2025] * 8, "week": [*range(1, 7), *range(1, 9)], "y": np.arange(14.) % 5})
f = lambda x: S.add_form(x.copy(), "team", ["y"])
a = f(d); e = d.copy(); e.loc[11:, "y"] = 99; b = f(e)
cols = ["base_y", "l3_y", "exp_y"]
assert a.loc[:11, cols].equals(b.loc[:11, cols])
assert a.l3_y[11] == d.y[8:11].mean()
assert a.l3_y[6:9].isna().all()   # needs 3 games this season
assert (S.streak(a, "team", "y")[:11] == S.streak(b, "team", "y")[:11]).all() and S.streak(a, "team", "y")[6] == 0
print("ok")
