"""python3 tools/test_cashout.py: early cash-out tracking (bid side, thresholds, saved vs hold)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader import cashout as K

bbo = {"bestBid": {"value": "0.0800"}, "bidShares": "5", "bestAsk": {"value": "0.9000"}, "askShares": "100"}
assert K.our_bid(bbo, True) == (0.08, 5.0)
px, q = K.our_bid(bbo, False); assert abs(px - 0.10) < 1e-9 and q == 100   # NO side sells into the YES ask
assert K.our_bid({}, True) == (None, 0.0)
p = {"shares": 20, "cost": 9.6, "fee": 0.4}
for b in (0.45, 0.30, None, 0.12, 0.08, 0.20):
    K.observe(p, b, 5 if b == 0.08 else 50)
assert p["co_checks"] == 6 and p["co_min"] == 0.08 and p["co_max"] == 0.45 and p["co_last"] == 0.20
assert p["co_hit"]["0.30"] == [0.3, 50] and p["co_hit"]["0.15"] == [0.12, 50] and "0.05" not in p["co_hit"]
lost = K.row("x", p, 0.0, "t")
assert lost["pnl_hold"] == -10.0 and "saved_5" not in lost
assert abs(lost["saved_15"] - (20 * 0.12 - 0.0695 * 0.12 * 0.88 * 20)) < 0.01   # sold all 20 at 12c
assert abs(lost["saved_10"] - (5 * 0.08 - 0.0695 * 0.08 * 0.92 * 5)) < 0.01      # only 5 shares bid at 8c
won = K.row("x", p, 1.0, "t")
assert won["saved_30"] < -13                                                    # cutting a comeback costs money
K.C.LIVE_BOOKS = {"live_book": "test"}
# track(): one BBO call per US market, paper copy borrows the slug from the real copy
pf = {"books": {"real": {"positions": {"w:t": {"us_slug": "s", "long": False, "shares": 1, "cost": 1, "fee": 0}}},
                next(iter(K.C.LIVE_BOOKS)): {"positions": {"w:t": {"shares": 1, "cost": 1, "fee": 0}}}}}
calls = []
class R:
    def json(self): return {"marketData": bbo}
K.track(pf, get=lambda url, timeout: calls.append(url) or R())
paper = pf["books"][next(iter(K.C.LIVE_BOOKS))]["positions"]["w:t"]
assert len(calls) == 1 and paper["us_slug"] == "s" and paper["us_long"] is False and abs(paper["co_last"] - 0.10) < 1e-9
print("cashout tests ok")
