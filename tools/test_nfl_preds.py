"""Checks for models/nfl/predict.py on made-up games: signs, no look-ahead, QB and saved results. No network."""
import os, sys, tempfile
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "nfl"))
import predict as N

rng, T = np.random.default_rng(0), list("ABCDEFGH")
strength = dict(zip(T, range(8)))   # H is 7 points better than A on offense
rows = []
for k in range(400):
    h, a = rng.choice(T, 2, replace=False); dome, mph = float(k % 2), 0.0 if k % 2 else float(rng.integers(0, 20))
    env = 2 * dome - 0.2 * mph
    rows.append(dict(game_id=str(k), season=2020, week=k // 20, gameday=pd.Timestamp("2020-01-01") + pd.Timedelta(days=k), home_team=h, away_team=a,
                     location="Home", indoor=dome, mph=mph, home_qbv=0.0, away_qbv=0.0, home_score=20 + 2 + strength[h] + env, away_score=20 + strength[a] + env))
g = pd.DataFrame(rows); g["result"] = g.home_score - g.away_score; g["total"] = g.home_score + g.away_score
g.loc[::3, "home_qbv"] = 0.1; g.loc[::3, "home_score"] += 0.1 * N.DB_PER_GAME   # QB worth his full value

asof = pd.Timestamp("2020-12-01"); model = N.fit(g, asof, 2020, lam=0.01)
def line(**kw):
    h, a = N.points(pd.DataFrame([{**dict(home_team="H", away_team="A", location="Home", indoor=1.0, mph=0.0, home_qbv=0.0, away_qbv=0.0), **kw}]), model)
    return round((h - a)[0], 1), round((h + a)[0], 1)
assert line() == (9.0, 53.0), line()                                              # +7 team, +2 home field
assert line(location="Neutral") == (7.0, 51.0), line(location="Neutral")
assert line(indoor=0.0, mph=10.0) == (9.0, 45.0), line(indoor=0.0, mph=10.0)      # wind and no dome lower the total only
assert line(home_qbv=0.1) == (12.6, 56.6), line(home_qbv=0.1)
late = g.copy(); late.loc[late.gameday >= asof, ["home_score", "away_score"]] = 99
assert np.allclose(N.fit(late, asof, 2020, lam=0.01)[1], model[1])                      # later games can't leak in

# market ratings: past lines become each team's implied points, games without a line are dropped; both fits agree -> weights apply
mk = N.market(pd.DataFrame({"spread_line": [3.0, np.nan], "total_line": [45.0, 44.0], "home_score": [0, 1], "away_score": [50, 2]}))
assert mk[["home_score", "away_score"]].values.tolist() == [[24.0, 21.0]], mk
ln = g.assign(spread_line=g.home_score - g.away_score, total_line=g.home_score + g.away_score)
assert np.allclose(N.fit(N.market(ln), asof, 2020, lam=0.01)[1], model[1])
m, t = N.blend((24.0, 20.0), (23.0, 21.0), 2)
assert abs(m - (N.M_W[0] * 4 + N.M_W[1] * 2 + N.OUT_PTS * 2)) < 1e-9 and abs(t - (sum(N.T_W) * 44 + N.T_INT)) < 1e-9
gx = ln.assign(home_qbx=ln.home_qbv, away_qbx=ln.away_qbv); wk = max(gx.week)
hid = gx.assign(**{c: np.where(gx.week == wk, 99.0, gx[c]) for c in ("spread_line", "total_line", "result", "home_score")})
assert np.allclose(*[x[x.week == wk][["margin", "points"]] for x in (N.walk(gx, 2020), N.walk(hid, 2020))])   # a week's own lines can't leak in

# starter: the schedule's name first, then the depth chart; blanks and Out/Doubtful QBs are skipped, for that week only
chart, out = [("a", "A"), ("b", "B")], {(5, "s"), (5, "a")}
assert [N.starter(l, chart, w, out)[0] for l, w in ((("s", "S"), 4), (("s", "S"), 5), ((np.nan, np.nan), 4), ((np.nan, np.nan), 5))] == ["s", "b", "a", "b"]
assert N.starter((np.nan, np.nan), [], 4, out) == (None, "unknown")

# weather: rain adds up over the kickoff hour and the next three, only for games within a day; domes get none
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from polytrader import model_bets as MB
now = pd.Timestamp("2026-01-04T15:00Z")
MB.forecast = lambda team, start: {"time": list(pd.date_range(start.floor("D"), periods=48, freq="h").strftime("%Y-%m-%dT%H:00")),
                                   "wind_speed_10m": list(range(48)), "precipitation": [9.0] * 18 + [0.5] * 4 + [9.0] * 26}
up = N.add_weather(pd.DataFrame({"home_team": ["BUF", "BUF", "DET"], "location": "Home", "indoor": [0.0, 0.0, 1.0],
                                 "start": pd.to_datetime(["2026-01-04T18:00Z", "2026-01-06T18:00Z", "2026-01-04T18:00Z"])}), now)
assert up.rain[0] == 2.0 and up.rain[1:].isna().all() and list(up.mph) == [18, 18, 0], up

# QB value: only dropbacks before the game count, unknown QBs get replacement level
gg = pd.DataFrame({"game_id": ["1", "2"], "gameday": pd.to_datetime(["2020-09-01", "2020-09-08"]), "home_qb": ["q", "q"], "away_qb": [None, "x"]})
qb = pd.DataFrame({"game_id": ["1", "1"], "season": 2020, "id": ["q", "z"], "dropbacks": [150, 150], "epa": [30.0, -30.0]})
home, away = N.qb_values(gg, qb, gg)
assert home[0] == N.REPLACEMENT and home[1] > 0 and away == [N.REPLACEMENT] * 2, (home, away)
assert N.qb_values(gg[1:], qb, gg)[0] == home[1:]   # same answer when asked about the upcoming game alone

# missing starters: share over the last 8 games, only games already played, QBs and Questionable ignored, moved teams joined
wk = pd.DataFrame({"game_id": [f"m{i}" for i in range(9)], "season": 2019, "week": range(1, 10), "gameday": pd.date_range("2019-09-01", periods=9, freq="7D"),
                   "home_team": "LV", "away_team": "KC"})
sn = pd.DataFrame([dict(season=2019, week=w, team="OAK", pfr_player_id=p, offense_pct=0.8, defense_pct=0.0) for w in range(1, 10) for p in "abc" if p != "b" or w > 4])
ids = pd.DataFrame({"gsis_id": ["A", "B", "C"], "pfr_id": ["a", "b", "c"]})
ij = pd.DataFrame([dict(season=2019, week=9, team="OAK", gsis_id=i, position=p, report_status=r) for i, p, r in
                   (("A", "T", "Out"), ("B", "WR", "Doubtful"), ("C", "QB", "Out"), ("C", "CB", "Questionable"))])
h, a = N.missing(wk, ij, sn, ids)
assert np.allclose(h, [0] * 8 + [0.8 + 0.4]) and not a.any(), (h, a)

# saved file: a started game keeps its last prediction and gets its score; an upcoming one is replaced
with tempfile.TemporaryDirectory() as d:
    N.PREDS = os.path.join(d, "p.csv")
    row = lambda i, m: {"game_id": i, "start_utc": "2026-01-0" + i[1], "pred_margin": m}
    none = pd.DataFrame({"game_id": ["g1", "g2"], "result": [np.nan] * 2, "total": [np.nan] * 2})
    N.save_preds(pd.DataFrame([row("g1", 3.0), row("g2", 1.0)]), none)
    N.save_preds(pd.DataFrame([row("g2", 5.0)]), none.assign(result=[7, np.nan], total=[41, np.nan]))
    p = pd.read_csv(N.PREDS)
    assert list(p.pred_margin) == [3.0, 5.0] and p.result[0] == 7 and p.total[0] == 41 and pd.isna(p.result[1])
print("nfl preds ok")

# saved market prices: last price at or before each time, blank before the first one
import us_prices as U
p = U.at_hours([{"timestamp": 0, "longPrice": 0.4, "shortPrice": 0.62}, {"timestamp": 3600, "longPrice": 0.5, "shortPrice": None}], 7200)
assert (p["l_2"], p["l_1.5"], p["l_1"], p["l_0"], p["s_1.5"], p["s_1"], p["l_3"]) == (40, 40, 50, 50, 62, None, None)
print("us prices ok")

# playoff seeds from real results: every wild-card game since 2003 pairs seeds that add up to 9 (2-7, 3-6, 4-5), better seed at home
import stakes as S
old = pd.read_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "nfl", "games.csv.gz"), low_memory=False)
old = old.replace({"home_team": N.MOVED, "away_team": N.MOVED})
for s, d in old[old.season.between(2003, 2025)].groupby("season"):
    r, wc = d[d.game_type == "REG"], d[d.game_type == "WC"]
    order = S.seeds(*S.tables(r.home_team, r.away_team, r.result), np.random.default_rng(0))
    want = {(S.TEAMS[c[i]], S.TEAMS[c[7 - i]]) for c in order for i in range(1 if s >= 2020 else 2, 4)}
    assert want == set(zip(wc.home_team, wc.away_team)), s

# locked seeds: last week only, and that week's results change nothing
d = old[old.season == 2024].reset_index(drop=True); end = (d.week == 18) & (d.game_type == "REG")
lock = S.locked(d); teams = set(d.home_team[lock[0] == 1]) | set(d.away_team[lock[1] == 1])
assert teams == {"KC", "BUF", "HOU", "PHI"} and lock[:, ~end].sum() == 0
assert (S.locked(d.assign(result=d.result.mask(end))) == lock).all()
early = d.assign(result=d.result.mask(d.week >= 14)); assert S.locked(early).sum() == 0   # five weeks unplayed: nobody is locked
assert N.blend((20, 20), (20, 20), lock=1)[0] == N.LOCKED
print("nfl stakes ok")
