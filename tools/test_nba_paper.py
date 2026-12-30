"""Checks for models/nba/paper.py on made-up data: picks, tags, prices, settling, and that a game not played yet never changes ratings. No network."""
import os, sys
import numpy as np, pandas as pd
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "models/nba")
import alternating as A, paper as P

# totals: points off the median line, best line for our side, then best odds
b = {"68": (220.5, -110, -110), "69": (221.5, -105, -115), "71": (220.5, -120, 100)}
assert P.pick_total(228.5, b)[:3] == ("over", 220.5, "68") and P.pick_total(228.5, b)[4] == 8
s = P.pick_total(214., b); assert s[:3] == ("under", 221.5, "69") and abs(s[3] - (1 + 100 / 115)) < 1e-9 and s[4] == 6.5

# book tags: one bet per player and stat, merged tags, outlier prices only under tag 3
S = pd.DataFrame(dict(game_id=1, who=["a", "a", "b", "c"], stat="pts", side="over", line=10.5, book=[68, 69, 68, 68], dec=[1.95, 1.90, 2.2, 1.9], blend=[.56, .56, .56, .50], fair=[.51, .51, .50, .50]))
t = P.tag_books(S).set_index("who").tags.to_dict(); assert t == {"a": "3|4", "b": "3"}

# polymarket: best side by edge after the fee, 60%+ sure, 20-80c
r = pd.DataFrame(dict(game_id=1, athlete_id=[1, 1, 2, 3], stat="pts", yes=[.55, .30, .60, .90], no=[.46, .71, .41, .11], p=[.70, .40, .62, .99], line=10))
x = P.pick_polymarket(r); assert len(x) == 1 and x.side.iloc[0] == "yes" and x.ask.iloc[0] == .55
x = P.pick_polymarket(pd.DataFrame(dict(game_id=1, athlete_id=[1], stat="pts", yes=[.5], no=[.51], p=[.3], line=10))); assert x.side.iloc[0] == "no" and abs(x.prob.iloc[0] - .7) < 1e-9

# settling
G = pd.DataFrame(dict(game_id=[1], home_score=[110], away_score=[100])); B = pd.DataFrame(dict(game_id=[1, 1], athlete_id=[5, 6], minutes=[30., 0.], points=[20., 0.], reb=[5., 0.], assists=[3., 0.], three_point_field_goals_made=[2., 0.]))
row = lambda **k: dict.fromkeys(P.FIELDS) | dict(game_id=1, status="open", dec=1.9, date="2026-12-28") | k
L = pd.DataFrame([row(log="totals", tags="1|2", side="over", line=205.5), row(log="totals", tags="2", side="under", line=210.), row(log="books", tags="3", side="under", line=20.5, stat="pts", athlete_id=5),
                  row(log="books", tags="4", side="over", line=1.5, stat="pts", athlete_id=6), row(log="books", tags="3|4", side="over", line=5.5, stat="reb", athlete_id=5), row(log="polymarket", tags="5", side="no", slug="s", dec=1.6),
                  row(log="polymarket", tags="5", side="yes", slug="refund", dec=2.), row(log="polymarket", tags="5", side="yes", slug="later"), row(log="totals", tags="2", side="over", line=200.5, game_id=9)])
for c in ("win", "pnl"): L[c] = L[c].astype(float)
Z = P.settle(L, G, B, {"s": 0., "refund": .45})
assert Z.status.tolist() == ["settled", "void", "settled", "void", "settled", "settled", "void", "open", "open"]
assert np.allclose(Z.pnl[:7], [.9, 0, .9, 0, -1, .6, -.1])
q = P.summary(Z).set_index("test"); assert q.settled.to_dict() == {"1": 1, "2": 1, "3": 2, "4": 1, "5": 1, "6": 0, "7": 0, "8": 0} and q.open["2"] == 1 and abs(q.roi["5"] - .25) < 1e-9

# an upcoming game: inputs from the past only, ratings untouched, but the next game knows the team played
def box(i, t, pts): return [dict(game_id=i, team_id=t, athlete_id=10 * t + j, athlete_display_name=f"P {t}{j}", starter=j < 5, minutes=30., points=pts, reb=5., assists=3., value=9., offensive_rebounds=1., turnovers=1., field_goals_attempted=10.,
                                 three_point_field_goals_made=1., free_throws_attempted=2., three_point_field_goals_attempted=3., steals=1., blocks=0.) for j in range(8)]
days = pd.date_range("2026-11-01", periods=12)
G = pd.DataFrame([dict(game_id=i, season=2027, season_type=2, date=d, tip=d, neutral=False, home_id=1, away_id=2, home_score=112, away_score=96) for i, d in enumerate(days)]); B = pd.DataFrame([r for i in range(12) for t, p in ((1, 14.), (2, 12.)) for r in box(i, t, p)])
G["future"] = [False] * 10 + [True] * 2
u = G[G.future].assign(home_name="x", away_name="y"); past = B[B.game_id < 10]
e = P.expected(past, G[~G.future], u, set()); assert len(e) == 32 and e.starter.sum() == 20
past = past.assign(athlete_display_name=["A" + chr(97 + i % 100 % 26) if i else "Star" for i in past.athlete_id]); past.loc[past.athlete_id == 10, "athlete_display_name"] = "Star Man"
e = P.expected(past, G[~G.future], u, {"star man"}); assert len(e) == 30 and 10 not in set(e.athlete_id) and e[(e.game_id == 10) & (e.team_id == 1)].starter.sum() == 5
assert set(P.expected(past, G[~G.future], u, set(), {10: {13, 14, 15, 16, 17, 23, 24, 25, 26, 27}}).query("game_id == 10 and starter").athlete_id) == {13, 14, 15, 16, 17, 23, 24, 25, 26, 27}   # confirmed starters win
g, p = A.features(G, pd.concat([past, e])); a, b = g[g.game_id == 10].iloc[0], g[g.game_id == 11].iloc[0]
assert a.h_off == b.h_off and a.a_def == b.a_def and b.h_rest == 1 and b.h_last7 == a.h_last7 and a.h_miss_min > 20 and p[p.game_id == 11].s_pts.nunique() == p[p.game_id == 10].s_pts.nunique()

# shooting totals: inputs only use games finished two or more days earlier, and an unplayed game gets the same inputs as in the history
import shooting as X
rng = np.random.default_rng(0); days = pd.date_range("2025-11-01", periods=40)
G = pd.DataFrame([dict(game_id=i, season=2026, date=days[i // 2], home_id=1 + i % 2 * 2, away_id=2 + i % 2 * 2, home_score=110, away_score=100) for i in range(80)])   # 4 teams, 2 games a day
C = ["points", "field_goals_made", "field_goals_attempted", "three_point_field_goals_made", "three_point_field_goals_attempted", "free_throws_made", "free_throws_attempted", "offensive_rebounds", "defensive_rebounds", "turnovers"]
B = pd.DataFrame([dict(game_id=i, team_id=t, **dict(zip(C, m + rng.integers(0, 6, 10)))) for i in range(80) for t in ((1, 2), (3, 4))[i % 2] for m in [np.array([105, 38, 85, 10, 32, 16, 20, 9, 32, 11])]])
at = lambda g, b: X.inputs(g, b, G[G.game_id == 60].assign(line=220.))[X.COLS].to_numpy()
late = B.copy(); late.loc[late.game_id >= 58, C] += 9; early = B.copy(); early.loc[early.game_id == 56, "three_point_field_goals_made"] += 9
full = at(G, B); assert full.shape == (1, len(X.COLS)) and np.allclose(full, at(G, late)) and np.allclose(full, at(G[G.game_id < 58], B[B.game_id < 58])) and not np.allclose(full, at(G, early))
assert len(X.inputs(G, B, G[G.game_id < 22].assign(line=220.))) == 0 and len(X.inputs(G, B, G[G.game_id == 22].assign(line=220.))) == 1   # 10 games each first

u = pd.DataFrame([dict(game_id=60, season=2026, date=days[30], tip=days[30], hours=20., home="A", away="B", home_id=1, away_id=2, home_name="Los Angeles Clippers", away_name="Portland Trail Blazers")]); base = lambda r: dict(game_id=r.game_id)
lines = {60: {"68": (220.5, -110, -110), "69": (221.5, -110, -110), "30": (219.5, -110, -110)}}; keep = X.score
for z, want in ((2., ("6|7", "over", 220.5, "open")), (-1.3, ("6", "under", 221.5, "open")), (.5, ("", "over", 220.5, "pass"))):
    X.score = lambda M, g: [z]; q = P.shooting(u, lines, base, lambda s: (G, B))[0]; assert (q["tags"], q["side"], q["line"], q["status"]) == want
X.score = keep
assert P.shooting(u, lines, base, lambda s: 1 / 0)[0]["status"] == "error"

usd = lambda v: {"value": str(v)}
mk = lambda s, l, b, a: dict(slug=s, line=l, sportsMarketType="basketball_team_full_game_total", bestBidQuote=usd(b), bestAskQuote=usd(a), closed=False)
ms = [mk("a", 218.5, .55, .57), mk("b", 220.5, .49, .51), mk("c", 222.5, .43, .45)]
import pull
pull.events = lambda d: [(dict(teams=[dict(name="LA Clippers"), dict(name="Portland Trail Blazers")]), ms)]
pull.N = type("N", (), dict(get=staticmethod(lambda s: dict(marketData=dict(bids=[dict(px=usd(.49), qty="1000")], offers=[dict(px=usd(.52), qty="1000")])))))
for side, a in (("over", .52), ("under", .51)):
    q = P.shooting_us(u, {60: side}, base)[0]; assert (q["slug"], q["line"], q["side"]) == ("b", 220.5, side) and abs(1 / q["dec"] - a - P.FEE * a * (1 - a)) < 1e-4
assert P.even_total([mk("a", 200.5, .9, .92)], pull.cents) is None and P.shooting_us(u, {}, base) == []
Z = P.settle(pd.DataFrame([row(log="shooting", tags="6|7", side="under", line=211.5, game_id=60), row(log="shooting_us", tags="8", side="over", line=209.5, slug="b", game_id=60), row(log="shooting_us", tags="8", side="over", line=210.5, slug="b", game_id=60)]).astype(dict(win=float, pnl=float)), G, B.assign(athlete_id=1, minutes=30.), {})
assert Z.win.tolist() == [1, 1, 0]
print("nba paper tests ok")
