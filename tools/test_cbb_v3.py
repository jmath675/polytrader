"""Checks for models/cbb/v3.py on made-up data: shooting luck, roster changes, hindsight. No network."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "cbb"))
import v3

# luck: average shooting is 1/3; team 1 made 5 more threes than average (15 points), so 40% of that = 6 comes off. No box score = unchanged
g = pd.DataFrame({"event_id": [1, 9], "home_id": [1, 1], "away_id": [2, 2], "home_score": [80., 80.], "away_score": [70., 70.]})
out = v3.deluck(g, pd.DataFrame({"game_id": [1, 1], "team_id": [1, 2], "fg3m": [15, 5], "fg3a": [30, 30]}))
assert out.home_score.round(6).tolist() == [74, 80] and out.away_score.round(6).tolist() == [76, 70], out

# roster: equal teams; A keeps everyone, B loses its star to C, D's roster isn't known yet
S = ["fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf"]
row = lambda t, a, pts: {"team_id": t, "athlete_id": a, "games": 30, "minutes": 900, "points": pts, **{s: 0 for s in S}}
last = pd.DataFrame([row(t, f"{t}{i}", 600 if i == 0 else 150) for t in "ABCD" for i in range(5)])
now = last[~last.athlete_id.eq("B0") & last.team_id.ne("D")]
now = pd.concat([now, pd.DataFrame([row("C", "B0", 1)])])
end, conf = {t: (5., 5.) for t in "ABCD"}, dict(A=1, B=1, C=1, D=1)
r = v3.preseason(end, last, now, conf)
assert r["C"][0] > r["A"][0] > r["B"][0], r
assert abs(r["D"][0] - 5 * (v3.OFF["own"] + v3.OFF["conf"])) < 1e-9, r      # unknown roster = average turnover
later = now.assign(points=9999, minutes=1)
assert v3.preseason(end, last, later, conf) == r                              # this season's stats are never used
assert "E" not in v3.preseason(end, last, now, {**conf, "E": 1})             # new D1 team: no prior
print("cbb_v3 ok")
