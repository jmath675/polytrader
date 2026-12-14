"""python3 tools/test_profiles.py: point-in-time and streak logic of tools/profiles.py."""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import pandas as pd, numpy as np
import profiles as P

def bet(t, roi, trader="a", settle=None):
    return {"trader": trader, "t": t, "settle_t": settle if settle is not None else t + 10, "price": .5, "roi": roi,
            "clv_c": 1.0, "hours_before": 1.0, "mkt": "nba ml", "timing": "same day", "band": "35-50c"}

p = P.TraderProfile("a")
for r in (1, 1, -1, -1, -1): p.add(bet(0, r))
assert p.streak == -3 and p.n == 5
assert abs(p.roi() - (-1 / 25)) < 1e-12
n, shr, clv = p.sector("mkt", "nba ml")
assert n == 5 and abs(shr - (-1 + 20 * p.roi()) / 25) < 1e-12 and clv == 1.0

# no look-ahead: a bet only sees copies settled before it
f, _ = P.walk(pd.DataFrame([bet(0, 1.0, settle=100), bet(50, -1.0, settle=60), bet(70, 0.0), bet(200, 0.0)]))
assert list(f.n) == [0, 0, 1, 3], list(f.n)
assert list(f.streak) == [0, 0, -1, 1]
print("ok")
