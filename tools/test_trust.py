"""Checks the trust/settle math on a known game: 2026_14_BUF_GB, BUF 40 at GB 37 (home result -3, total 77)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader import trust as T
g = next(x for x in T.games() if x["game_id"] == "2026_14_BUF_GB")
s = "nfl-buf-gb-2026-12-13"
fav = T.nfl_trust("Spread: Bills (-2.5)", "Bills", s)["trust"]; dog = T.nfl_trust("Spread: Bills (-2.5)", "Packers", s)["trust"]
assert abs(fav + dog - 1) < 1e-3, (fav, dog)
assert T.won("Spread: Bills (-2.5)", "Bills", g) == 1 and T.won("Spread: Bills (-3.5)", "Bills", g) == 0
assert T.won("Bills vs. Packers", "Packers", g) == 0 and T.won("Bills vs. Packers: O/U 51.5", "Over", g) == 1
o = T.nfl_trust("Bills vs. Packers: O/U 51.5", "Over", s)["trust"]; u = T.nfl_trust("Bills vs. Packers: O/U 51.5", "Under", s)["trust"]
assert abs(o + u - 1) < 1e-3
ml = T.nfl_trust("Bills vs. Packers", "Bills", s)["trust"]  # model has BUF by ~2.6 -> > 50%
assert ml > 0.5 and T.nfl_trust("Bills vs. Packers: 1H O/U 24.5", "Over", s) is None
print("trust ok", round(fav, 3), round(ml, 3))
