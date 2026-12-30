"""python3 tools/test_trends.py : team records on the Team Trends tab (sides, pushes, favorites, hot teams)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models"))
import pandas as pd
from trends import frame, hot, record, sides

g = pd.DataFrame([("A", "B", 100, 95, False, -3.5, 190.5), ("B", "A", 90, 90 + 3, False, -2, 183), ("A", "B", 80, 83, True, 3, 170)],
                 columns=["home", "away", "home_score", "away_score", "neutral", "s", "t"]).assign(season=2027, d=["1", "2", "3"])
f = frame(g, g.d, g.s, g.t); d = sides(f)
a, b = (record(d[d.team == t]) for t in "AB")
#            won        fav        dog        cover      cov fav    fav home   fav away   cov dog    dog home   dog away   over       over home  over away
assert a == [[2, 1, 0], [1, 0, 0], [1, 1, 0], [2, 0, 1], [1, 0, 0], [1, 0, 0], [0, 0, 0], [1, 0, 1], [0, 0, 0], [1, 0, 0], [1, 1, 1], [1, 0, 0], [0, 0, 1]], a
assert b == [[1, 2, 0], [1, 1, 0], [0, 1, 0], [0, 2, 1], [0, 1, 1], [0, 1, 0], [0, 0, 0], [0, 1, 0], [0, 0, 0], [0, 1, 0], [1, 1, 1], [0, 0, 1], [1, 0, 0]], b
assert record(sides(frame(g, g.d, g.s, g.t, fav=-g.s * 0 - 1)))[1] == [2, 1, 0]   # NHL: favorite given by the moneyline, not the spread
h = pd.DataFrame(dict(team="A", season=1, cov=[1, 1, 0, -1, 1]))   # after 2 graded games: 100% -> lost, then 67% -> covered
assert hot(h, "cov", 2) == [50.0, 2], hot(h, "cov", 2)
print("trends ok")
