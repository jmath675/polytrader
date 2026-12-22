"""Checks for models/cbb/tests/book_weights.py and models/odds.py on made-up data. No network."""
import os, sys
import numpy as np, pandas as pd
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
os.chdir(R); sys.path[:0] = ["models/cbb/tests", "models"]
import book_weights as W, odds

# weights are learned from earlier weeks only: changing the last week's results must not change any fair value
r = np.random.default_rng(0)
x = pd.DataFrame({"tip": pd.date_range("2026-11-02", periods=400, freq="2h").strftime("%Y-%m-%dT%H:%M:%SZ"), "mkt": r.normal(0, 5, 400)})
x["open"], x["model"] = x.mkt + r.normal(0, 2, 400), x.mkt + r.normal(0, 2, 400)
x["res"] = x.mkt + .5 * (x.open - x.mkt)
f, w = W.walk(x, ["open", "model"])
assert abs(w["open"] - .5) < 1e-6 and abs(w["model"]) < 1e-6, w
y = x.copy(); y.loc[y.tip >= "2026-11-30", "res"] += 50
assert W.walk(y, ["open", "model"])[0].equals(f) and f.notna().any() and f[x.tip < W.START].isna().all()

# a bet costs the ask plus the fee, and pays 100 on a win: fair margin 10 over a line of -0.5 at 50c is a clear buy
b = W.bets(pd.DataFrame({"type": ["full_game_spread"], "line": [-.5], "l": [50.], "s": [52.], "won": [1], "mkt": [0.]}), pd.Series([10.]))
assert abs(b.pnl.iloc[0] - (50 - W.C.FEE * 25)) < 1e-9, b

# line moves after tip are dropped
g = {"id": 1, "start_time": "2026-12-20T17:00:00.000Z", "home_team_id": 1, "away_team_id": 2, "teams": [{"id": 1, "full_name": "A"}, {"id": 2, "full_name": "B"}]}
h = [{"updated_at": f"2026-12-20T{t}:00:00.1Z", "value": 3, "odds": -110} for t in (16, 18)]
assert [q["t"] for q in odds.rows(g, {"15": {"event": {"spread": [{"side": "home", "history": h}]}}})] == ["2026-12-20T16:00:00"]
print("ok")
