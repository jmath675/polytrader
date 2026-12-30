"""Checks for models/polymarket.py: fee, side taken, quote rules, one bet a game and market, a game's own number. No network."""
import os, sys
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "models")
import numpy as np, pandas as pd, polymarket as P
D = pd.DataFrame({"event": ["a", "a", "a", "b", "c", "d"], "type": ["spread", "spread", "winner", "spread", "spread", "spread"], "line": [-3.5, -4.5, np.nan, 2.5, 1.5, 1.5], "l_1": [50, 45, 60, 50, 2, 50.0], "s_1": [52, 57, 42, 60, 99, 52], "won": [1, 0, 0, 1, 1, .5]})
x = P.quotes(D, "1"); assert x.index.tolist() == [0, 1, 2]                       # b: 10c wide, c: 2c quote, d: refunded
b = P.bets(x.assign(p=[.60, .56, .50])).set_index("type"); fee = lambda c: .0695 * c * (100 - c) / 100
assert len(b) == 2 and b.line["spread"] == -4.5 and b.long["spread"] and abs(b.cost["spread"] - 45 - fee(45)) < 1e-9 and b.pay["spread"] == 0     # the better of the two spreads
assert not b.long["winner"] and abs(b.cost["winner"] - 42 - fee(42)) < 1e-9 and b.pay["winner"] == 100
assert len(P.bets(x.assign(p=[.54, .47, .59]))) == 0 and len(P.bets(x.assign(p=[.70, .65, .80]))) == 0      # under 3c after the fee; too far from the price
m, e = P.center(x[x.type == "spread"], 11.2); assert e.tolist() == ["a"] and abs(m[0] - (3.5 + 11.2 * P.inv(np.array([.49]))[0])) < 1e-9
print("ok, polymarket scoring")
