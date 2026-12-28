"""Checks for models/nfl/independent.py on made-up games: signs, no look-ahead, betting lines ignored. No network."""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "nfl"))
import independent as I

rng, T = np.random.default_rng(0), list("ABCDEFGH")
rows = []
for k in range(400):
    h, a = rng.choice(8, 2, replace=False); q = float(rng.normal(0, 3))
    rows.append(dict(season=2025, gameday=pd.Timestamp("2025-01-01") + pd.Timedelta(days=k), home_team=T[h], away_team=T[a], location="Home",
                     qb_act=q, result=2 + h - a + q, steady=2 + h - a + q, spread_line=0.0))
g, asof, s = pd.DataFrame(rows), pd.Timestamp("2025-12-01"), 0.001
teams, b = I.fit(g, asof, 2025, s)
def line(**kw):
    d = pd.DataFrame([{**dict(home_team="H", away_team="A", location="Home", qb_exp=0.0), **kw}])
    return round(float((I.matrix(d, "qb_exp", teams) @ b)[0].mean()), 1)
assert line() == 9.0 and line(home_team="A", away_team="H") == -5.0, line()   # 7 points better, 2 home field
assert line(location="Neutral") == 7.0 and line(qb_exp=3.0) == 12.0
late = g.copy(); late.loc[late.gameday >= asof, ["result", "steady"]] = 99
assert np.allclose(I.fit(late, asof, 2025, s)[1], b)                         # later games can't leak in
assert np.allclose(I.fit(g.assign(spread_line=50.0), asof, 2025, s)[1], b)   # nor can betting lines
f = lambda **kw: float(I.final(pd.DataFrame([{"base": 3.0, **{k: 0.0 for k in I.EXTRA}, **kw}])).iloc[0])
assert f() == 3 and f(out=0.05) < 3 and f(short=2.5) < 3 < f(bye=7.0) and f(lock=1.0) < 3   # injuries, short week, locked seed hurt; a bye helps
assert f(gap_sacks=0.5) < 3 and f(gap_turnovers=0.5) < 3                                      # so do taking sacks and giving the ball away

# rest: home plays Sunday 8:20pm then Thursday 8:15pm (4 days), away had Sunday 1pm 11 days before
g = pd.DataFrame([["H", "B", "2025-09-14", "20:20"], ["C", "A", "2025-09-07", "20:15"], ["H", "A", "2025-09-18", "20:15"]], columns=["home_team", "away_team", "gameday", "gametime"])
g = g.assign(season=2025, game_id=list("123"), gameday=pd.to_datetime(g.gameday), home_qb_id="x", away_qb_id="x")
team = pd.DataFrame([dict(game_id="1", posteam=t, plays=60, dropbacks=40, epa=5.0, success=k, sacks=2, interceptions=1, fumbles_lost=0, st_epa=e) for t, k, e in (("H", 30, 2.0), ("B", 24, 0.0))])
qb = pd.DataFrame(dict(season=[2025], game_id=["1"], id=["x"], epa=[1.0], dropbacks=[30]))
g["result"] = 3.0
d = I.prepare(g, team, qb, ("home_qb_id", "away_qb_id")); p = d.iloc[2]
assert abs(p.short - 2.5) < 0.01 and abs(p.bye + 4) < 0.01, (p.short, p.bye)
assert abs(d.steady[0] - (I.SUCCESS * 0.1 + I.SPECIAL * 2)) < 1e-9 and d.steady[1] == 3 and d.home_sacks[0] == 0.05   # no play-by-play: the score is used

# injuries: a star counts at the 5% cap, a cheap starter for little, injured reserve counts, QBs and later contracts don't
g = pd.DataFrame(dict(game_id=["1", "2"], season=2025, week=[1, 2], gameday=pd.to_datetime(["2025-09-07", "2025-09-14"]), home_team="H", away_team="A"))
ids = pd.DataFrame(dict(gsis_id=["star", "cheap", "qb"], pfr_id=["s", "c", "q"]))
snaps = pd.DataFrame([dict(season=2025, week=1, team="H", pfr_player_id=k, offense_pct=0.0, defense_pct=1.0) for k in "scq"])
pay = pd.DataFrame(dict(gsis_id=["star", "cheap", "cheap", "qb"], year_signed=[2024, 2023, 2026, 2024], apy_cap_pct=[0.16, 0.01, 0.10, 0.2]))
row = lambda who, pos, **kw: pd.DataFrame([dict(season=2025, week=2, team="H", gsis_id=who, position=pos, **kw)])
none = row("star", "DE", report_status="Questionable")
val = lambda inj=none, ir=row("nobody", "DE"): round(I.missing(g, inj, ir, snaps, ids, pay)[1] * 8, 4)
assert val() == 0 and val(row("star", "DE", report_status="Out")) == 0.05 and val(row("cheap", "LB", report_status="Out")) == 0.01
assert val(ir=row("star", "DE")) == 0.05 and val(row("qb", "QB", report_status="Out")) == 0

# matchups: later games can't leak in
rows = [dict(season=2025, gameday=pd.Timestamp("2025-01-01") + pd.Timedelta(days=k), home_team=T[k % 8], away_team=T[(k * 3 + 1) % 8 if (k * 3 + 1) % 8 != k % 8 else (k + 1) % 8],
             **{f"{s}_{c}": float(rng.normal() + (k % 8 == 7 and s == "home")) for s in ("home", "away") for c in I.STATS}) for k in range(300)]
g = pd.DataFrame(rows); te, day = g.iloc[[250]], g.gameday[250]
late = g.copy(); late.loc[250:, "home_sacks"] = 99
assert np.allclose(I.matchups(te, g, day, 2025), I.matchups(te, late, day, 2025))
# the first line and prediction of a game are kept when a later run changes them; games with no line yet wait for one
now, new = pd.Timestamp("2026-12-29T15:00Z"), pd.DataFrame(dict(game_id=["a", "b"], pred_margin=[3.0, 1.0], book_margin=[2.5, np.nan]))
one = I.first_seen(new, pd.DataFrame(), now)
two = I.first_seen(new.assign(pred_margin=[5.0, 1.0], book_margin=[4.5, -1.0]), one, now + pd.Timedelta(days=1)).set_index("game_id")
assert two.first_line["a"] == 2.5 and two.first_pred["a"] == 3.0 and two.book_margin["a"] == 4.5 and two.first_line["b"] == -1.0
print("ok")
