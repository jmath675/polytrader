"""Checks for models/cbb/props.py on made-up data: payouts, the side taken, grading, no hindsight. No network."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "cbb"))
import props as P, numpy as np, pandas as pd
assert P.pay(pd.Series([-200., 150., 100.])).tolist() == [.5, 1.5, 1.0]

# profit: over 5.5 at +150 wins 1.5, under loses 1, a push returns the stake
m = pd.DataFrame({"side": ["over", "under", "under"], "real": [6, 6, 5.], "line": [5.5, 5.5, 5.], "over": 150., "under": -200.})
assert P.profit(m).tolist() == [1.5, -1, 0]

# chance: a projection far under the line takes the under, and the expected profit uses that side's odds
W = {"proj": {c: [0, 1, 0, 0, 0, 0, 0, 0] for c in P.BASE}, "edge": {c: [0, .1] for c in P.BASE}}
row = dict(book="open", stat="points", line=12.5, over=-110., under=-110., env=0., blowout=0., at_home=1., xstart=1., **{f"{a}_{c}": 0. for a in ("r", "opp") for c in P.BASE}, **{f"x_{c}": 8.0 for c in P.BASE})
q = P.chance(P.priced(pd.DataFrame([row])), W).iloc[0]; p = .5 + .1 * (8 - 12.5) / 13 ** .5
assert q.side == "under" and abs(q.p_over - p) < 1e-9 and abs(q.ev - ((1 - p) * (1 + 100 / 110) - 1)) < 1e-9

# hindsight: changing a player's latest game never changes his projection for it, and an unplayed game gets one
d = pd.DataFrame([(g, 1 + a // 5, a, g, 1. * (a < 5), 2 - a // 5) for g in range(1, 7) for a in range(10)], columns=["event_id", "team_id", "athlete_id", "day", "home", "opp_id"])
d["day"], d["starter"], d["min"] = pd.Timestamp("2026-12-01") + pd.to_timedelta(d.day, "D"), 1., 30.
for c in P.BASE: d[c] = 5. + d.athlete_id
last = pd.DataFrame(columns=["athlete_id", "games", "minutes", "points", "oreb", "dreb", "ast", "fg3m"], dtype=float); L = pd.DataFrame({"margin": 3., "total": 140.}, index=range(1, 7))
a = P.project(d, last, L); d2 = d.copy(); end = d2.event_id == 6; d2.loc[end, P.BASE + ["min"]] = np.nan; b = P.project(d2, last, L); k = (a.event_id == 6).to_numpy()
assert np.allclose(a.loc[k, "x_points"], b.loc[k, "x_points"], rtol=.02) and b.loc[k, "x_points"].notna().all()

# grading: played and over, played and under, sat out, not played yet
k = P.grade(pd.DataFrame({"event_id": [1, 1, 1, 9], "athlete_id": [0, 1, 77, 0], "stat": "points", "side": "over", "line": [4.5, 8.5, 3.5, 3.5]}), d)
assert k.result.tolist() == ["win", "loss", "void", ""], k.result.tolist()
print("cbb props ok")
