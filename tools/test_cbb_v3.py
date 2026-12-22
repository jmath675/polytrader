"""Checks for models/cbb/v3.py on made-up data: shooting luck, roster changes, hindsight. No network."""
import os, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "cbb"))
import v3

# luck: average shooting is 1/3; team 1 made 5 more threes than average (15 points), so 40% of that = 6 comes off. No box score = unchanged
g = pd.DataFrame({"event_id": [1, 9], "home_id": [1, 1], "away_id": [2, 2], "home_score": [80., 80.], "away_score": [70., 70.]})
out = v3.deluck(g, pd.DataFrame({"game_id": [1, 1], "team_id": [1, 2], "fg3m": [15, 5], "fg3a": [30, 30]}))
assert out.home_score.round(6).tolist() == [74, 80] and out.away_score.round(6).tolist() == [76, 70], out

# overtime: 88-80 after one overtime (45 minutes) counts as 40 minutes; a regulation game and a missing period don't change
box = pd.DataFrame({"game_id": [0], "team_id": [0], "fg3m": [1], "fg3a": [3]})
o = v3.deluck(pd.DataFrame({"event_id": [1, 2, 3], "home_id": 1, "away_id": 2, "home_score": 90., "away_score": 81., "period": [3, 2, None]}), box)
assert o.home_score.round(6).tolist() == [80, 90, 90] and o.away_score.round(6).tolist() == [72, 81, 81], o

# home edge: stays 3.0 even after 200 home wins by 30
w = pd.DataFrame({"home_id": [1, 2] * 100, "away_id": [2, 1] * 100, "home_score": 90., "away_score": 60., "neutral": False, "day": pd.Timestamp("2026-12-19", tz="UTC")})
assert all(abs(v3.R.fit(w, pd.Timestamp("2026-12-20", tz="UTC"), {}, **k)[4] - 3) < 1e-3 for k in (v3.P, v3.MARKET))

# small schools: S lost its past D1 games by 50, W by 20; an unseen school sits between them, home or away
day, cols = pd.Timestamp("2026-12-20", tz="UTC"), ["home_id", "away_id", "home_score", "away_score", "neutral", "day"]
past = pd.DataFrame([(1, 8, 100., 50., False, day)] * 10 + [(2, 9, 85., 65., False, day)] * 10, columns=cols)
v3.small_games = lambda s: ((past if s < 2027 else past.iloc[:0]).assign(season=s), {1, 2})
up = pd.DataFrame([(1, 8), (1, 9), (1, 7), (7, 1)], columns=["home_id", "away_id"]).assign(neutral=True, season=2027)
none = past.iloc[:0]
m, t = v3.predict_small(up, none, {1: (0., 0.), 2: (0., 0.)}, day, first=2026)
assert m[0] > m[2] > m[1] > 0 and abs(m[3] + m[2]) < 1e-9 and (t > 0).all(), (m, t)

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

# listed rosters: only teams that haven't played are looked up, and a list that is too short to be real is ignored
ps, asked = last.assign(season=2026), []
ps = pd.concat([ps, ps[ps.team_id.eq("A")].assign(season=2027)])
lists = {"B": ["C0"] + list("abcdefg"), "C": ["B0"], "D": []}
n = v3.add_rosters(ps, 2027, "ABCD", lambda t: asked.append(t) or lists[t]); n = n[n.season == 2027]
assert sorted(asked) == ["B", "C", "D"] and set(n.team_id) == {"A", "B"}, (asked, n)
q = v3.preseason(end, last, n, conf)
assert q["C"] == q["D"] == r["D"] and q["B"] != q["C"], q

# market: a home favourite by 4 with a total of 150 counts as 77-73, whatever the real score; no line = left out
real = v3.pd.read_csv
v3.pd.read_csv = lambda f: pd.DataFrame({"event_id": [1], "close_spread": [-4.], "close_total": [150.]})
k = v3.market(pd.DataFrame({"event_id": [1, 2], "home_score": [50., 60.], "away_score": [90., 61.]}), 2027)
v3.pd.read_csv = real
assert k[["event_id", "home_score", "away_score"]].values.tolist() == [[1, 77, 73]], k

# recent form: only earlier days count, a game without a line is skipped, and later results never change an earlier prediction
D = pd.to_datetime(["2026-12-01", "2026-12-03", "2026-12-05", "2026-12-07"], utc=True)
f = pd.DataFrame({"day": D, "home_id": [1, 1, 2, 1], "away_id": [2, 3, 3, 2]})
v = pd.Series([6., None, 3., 99.])
assert v3.form(f, v, 1).round(6).tolist() == [0, 4, 4, 2], v3.form(f, v, 1)         # 6/1.5; team 1's last game had no line, team 2's was 3/1.5
assert v3.form(f, v, 1, -1).round(6).tolist() == [0, 4, -4, -2], v3.form(f, v, 1, -1)
f = f.assign(own=140., mkt=140., quick=140., **{c: 20. for c in v3.BOX}, close=[145., 145., 145., None])
assert v3.totals(f.iloc[::-1]).sort_index().equals(v3.totals(f)) and v3.totals(f)[3] > v3.totals(f)[0]
assert v3.totals(f.assign(close=[145., 145., None, None]))[2] == v3.totals(f)[2]
# daily ratings: same answer as R.fit on the days before, blank games are predicted but not learned from, later results never matter
import numpy as np, ratings as R
rng = np.random.default_rng(0)
g = pd.DataFrame({"day": pd.Timestamp("2026-12-01", tz="UTC") + pd.to_timedelta(np.sort(rng.integers(0, 9, 40)), unit="D"), "home_id": rng.integers(1, 5, 40), "neutral": rng.random(40) < .3,
                  "home_score": rng.normal(75, 9, 40), "away_score": rng.normal(70, 9, 40)})
g["away_id"] = g.home_id % 4 + 1
prior, last = {1: (3., 1.), 2: (-2., 0.)}, g.day == g.day.max()
y = g[["home_score", "away_score"]].to_numpy()[:, :, None]
fit = lambda y: v3.daily(g, y, {t: np.array(p)[:, None] for t, p in prior.items()}, 71., 2.5, 50.)
want = R.predict(g[last], R.fit(g[~last], g.day.max(), prior, 2.5, 50., hca0=0.))[1]
assert np.allclose(fit(y)[0][last, 0], want), (fit(y)[0][last, 0], want)
assert np.allclose(fit(np.where(last.to_numpy()[:, None, None], np.nan, y))[0], fit(y)[0])

# box counts: possessions are shared, a game without a box score stays blank
b = pd.DataFrame({"game_id": 1, "team_id": [1, 2], "fga": [60, 50], "oreb": [10, 10], "tov": [10, 20], "fta": [0, 0], "pf": [15, 20], "fg3a": [20, 30]})
c = v3.box_counts(pd.DataFrame({"event_id": [1, 9], "home_id": 2, "away_id": 1}), b)
assert c[0, :, 0].tolist() == [60, 60] and c[0, :, 2].tolist() == [20, 15] and np.isnan(c[1]).all(), c
print("cbb_v3 ok")

