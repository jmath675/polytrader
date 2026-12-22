"""python3 tools/test_conviction.py: conviction sizing math."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader import conviction as V
rows = [{"side": "BUY", "token_id": "a", "timestamp": 100, "size": 10, "price": 0.5},
        {"side": "BUY", "token_id": "a", "timestamp": 125, "size": 20, "price": 0.5},
        {"side": "BUY", "token_id": "a", "timestamp": 200, "size": 99, "price": 0.5},   # after 30s: not counted
        {"side": "SELL", "token_id": "a", "timestamp": 101, "size": 5, "price": 0.5},
        {"side": "BUY", "token_id": "b", "timestamp": 50, "size": 4, "price": 0.25}]
fs = V.first_stakes(rows)
assert fs == {"a": (100, 15.0), "b": (50, 1.0)}, fs
assert V.multiplier(15, 10) == 1.5 and V.multiplier(100, 10) == 2.0 and V.multiplier(1, 10) == 0.5
assert V.multiplier(0, 10) == 1.0 and V.multiplier(15, None) == 1.0
assert V.dollar_multiplier(300, [100, 200, None]) == 2.0 and V.dollar_multiplier(9999, [100]) == 5.0
assert V.dollar_multiplier(0, [100]) == 1.0 and V.dollar_multiplier(50, [None]) == 1.0
from polytrader import config as C
b = C.BOOKS["agree_dollars"]
assert b["live_only"] and b["dollar_sized"] and "agree_dollars" not in C.LIVE_BOOKS and "live_only" not in C.BOOKS["slices_usgate"]
print("ok")
