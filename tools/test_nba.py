"""Checks for models/nba/predict.py on made-up games: minutes add up, a star sitting out hurts his team, no look-ahead. No network."""
import os, sys
import numpy as np, pandas as pd
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(ROOT); sys.path.insert(0, "models/nba")
import predict as P

m = P.expected_minutes([40, 40, 30, 30, 25, 20, 10, 10]); assert abs(m.sum() - 240) < 1 and m.max() <= 39
m = P.expected_minutes([30] * 9, [1] * 8 + [.5]); assert m[8] < m[0] and abs(m.sum() - 240) < 1

games, box = [], []
for k in range(30):
    games.append(dict(game_id=k, season=2026, home_id=1, away_id=2, final=True))
    for t in (1, 2):
        for i in range(9):
            star = i == 0
            box.append({**dict.fromkeys(P.STATS, 1.), "game_id": k, "team_id": t, "athlete_id": 10 * t + i, "minutes": 240 / 9, "play": 1., "points": 30. if star else 8., "plus_minus": 8. if star else -1.})
g, b = pd.DataFrame(games), pd.DataFrame(box)
full = P.lineups(g, b); pts = P.STATS.index("points")
out = b.copy(); out.loc[(out.game_id == 29) & (out.athlete_id == 10), "play"] = 0.
sat = P.lineups(g, out)
assert sat[29, pts] < full[29, pts] - 2 and sat[29, 2 * P.N + pts] == full[29, 2 * P.N + pts]       # only his team drops
assert sat[29, P.N + pts] < -2 and abs(full[29, P.N + pts]) < 1                                     # and it is below its usual lineup
late = b.copy(); i29 = (late.game_id == 29) & (late.team_id == 1)
late.loc[i29, "points"] = late.loc[i29, "points"].values[::-1]                                       # swap who scored in the last game
assert np.allclose(P.lineups(g, late)[29], full[29])                                                # its own box score must not matter

gg = pd.DataFrame(dict(home_id=[1] * 20, away_id=[2] * 20, season=[2026] * 20))
gap = P.line_gap(np.zeros(20), np.full(20, 4.), gg, -1); assert gap[0] == 0 and 2 < gap[-1] <= 4.01      # learns that the line rates team 1 higher
L = P.load()[2]; assert L.columns.is_unique and L.game_id.is_unique and L.game_id.notna().all()   # the saved lines files still fit together
print("nba tests ok")
