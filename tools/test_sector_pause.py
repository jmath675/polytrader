"""python3 tools/test_sector_pause.py: sector pause paper track (picks use only the past, pause and 14-day wait, frozen picks)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pandas as pd
from backtest import sector_pause as S

D = S.D
t, r = np.arange(1, 7) * D, np.array([-1, -1, -1, 1, 1, 1.])
assert list(S.running(t, r, t + 1, 3, 0)) == [True, True, False, False, True, True]      # pauses once 3 results are in and below 0
assert list(S.running(t, r, t + 1, 3, D)) == [True, True, False, False, False, True]     # then waits a day above breakeven
assert list(S.running(t, r, t, 3, 0)) == [True, True, True, False, False, True]          # a result at the same moment isn't known yet
assert S.running(t, r * 0, t + 1, 3, 0).all()                                            # exactly breakeven keeps betting

def bets(trader, sec, n, roi, t0=0, own=.1):
    ts = t0 + np.arange(n) * 100
    return pd.DataFrame(dict(trader=trader, sport=sec.split()[0], sec=sec, ts=ts, settled=ts + 50, roi=roi, own=own))
T0 = 100 * D
e = pd.concat([bets("a", "nba ml", 60, .1), bets("a", "nba total", 60, -.1), bets("a", "nba spread", 30, .2), bets("a", "mlb ml", 30, .2),
               bets("b", "nba ml", 99, .5), bets("c", "nba ml", 120, .5, own=-.1), bets("a", "nhl ml", 60, .9, T0)], ignore_index=True)
p = S.pick(e, e, T0)
assert p == {("a", "nba ml"): True, ("a", "nba total"): False}, p   # b: under 100 bets, c: down at own prices, nhl: after t0
p["a", "nba other"] = True
f = S.follow(p, e[e.trader == "a"])
assert set(zip(f.sec, f.pick)) == {("nba ml", "nba ml"), ("nba spread", "nba other")}   # the losing nba total is not copied as "other"
print("ok, sector pause")
