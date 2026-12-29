"""python3 tools/test_portal.py: the bet portal's order math, labels, one-send rule and access checks. No network, no keys."""
import os, sys, threading, time
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests
import portal as P

side = lambda d, lg, team=None: {"description": d, "long": lg, "team": {"name": team} if team else None}
M = {"slug": "m", "orderPriceMinTickSize": 0.001, "minimumTradeQty": 0.01, "title": "Chargers wins by over 1.5 points", "status": "MARKET_STATUS_OPEN",
     "sportsMarketType": "football_team_first_half_spread", "gameStartTime": "2027-01-03T01:00:00Z",
     "marketSides": [side("+1.50", True, "Chiefs"), side("-1.50", False, "Chargers")]}
px = lambda p, q: {"px": {"value": str(p)}, "qty": str(q)}
BOOK = {"state": "MARKET_STATE_OPEN", "bids": [px(.50, .01), px(.49, 100), px(.40, 1000)], "offers": [px(.52, .01), px(.53, 100), px(.60, 1000)]}
NOW = datetime(2026, 12, 29, tzinfo=timezone.utc)
b = lambda *a, **k: P.build(M, BOOK, *a, now=NOW, **k)
near = lambda x, y, e=1e-6: abs(x - y) < e

# labels: a spread names the side's own team, never the title's
assert P.side_label(M, True) == "Chiefs +1.5" and P.side_label(M, False) == "Chargers -1.5"
assert P.heading(M) == "Spread, first half"

# books from each side
assert P.levels(BOOK, True, True)[0] == (.52, .01) and P.levels(BOOK, False, True)[:2] == [(.50, .01), (.51, 100)]
assert P.levels(BOOK, True, False)[0] == (.50, .01) and P.levels(BOOK, False, False)[0] == (.48, .01)

# buy now, YES: looks past the 0.01-contract quote, never costs more than asked, sent as a manual IOC order
o, s = b(True, True, 20, False)
assert o["price"]["value"] == "0.5300" and o["intent"] == "ORDER_INTENT_BUY_LONG" and s["worst"] <= 20 + 1e-9 and s["total"] <= 20
assert o["tif"] == "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL" and o["manualOrderIndicator"].endswith("_MANUAL") and "participateDontInitiate" not in o
assert near(s["app_fee"] / s["fee"], .11 / .0695) and s["fill_qty"] == s["qty"] and not s["warn"]
# buy now, NO: the price sent is the YES price
o, s = b(False, True, 20, False)
assert o["price"]["value"] == "0.4900" and o["intent"] == "ORDER_INTENT_BUY_SHORT" and near(s["limit"], .51) and s["total"] <= 20
# thin book warns; a limit below the ask fills nothing
assert any("thin" in w for w in b(True, True, 200, False)[1]["warn"])
assert b(True, True, 20, False, limit=.51)[1]["fill_qty"] == 0
assert any("Only about" in w for w in b(True, True, 200, False, limit=.53)[1]["warn"])

# rest: post-only, no fee, expires at game start; refuses a price that would trade
o, s = b(True, True, 20, True)
assert o["participateDontInitiate"] is True and o["tif"].endswith("GOOD_TILL_DATE") and o["goodTillTime"] == M["gameStartTime"]
assert s["fee"] == 0 and s["qty"] == 40 and s["limit"] == .50
assert P.build(M, BOOK, True, True, 20, True, now=datetime(2027, 2, 1, tzinfo=timezone.utc))[0]["tif"].endswith("GOOD_TILL_CANCEL")
o, s = b(False, True, 20, True)
assert o["price"]["value"] == "0.5200" and s["limit"] == .48
# sells
o, s = b(True, False, 50, False)
assert o["intent"] == "ORDER_INTENT_SELL_LONG" and o["price"]["value"] == "0.4900" and o["quantity"] == 50 and s["total"] < 24.6
o, s = b(False, False, 50, False)
assert o["intent"] == "ORDER_INTENT_SELL_SHORT" and o["price"]["value"] == "0.5300" and near(s["limit"], .47)


def bad(f, *a, **k):
    try:
        f(*a, **k)
    except P.Bad:
        return True


assert bad(b, True, True, 20, True, limit=.53) and bad(b, True, False, 5, True, limit=.49)
assert all(bad(b, True, True, x, False) for x in (0, -5, float("nan"), float("inf"), .001))
assert bad(b, True, True, 20, False, limit=1.2) and bad(b, True, True, 20, False, limit=float("nan"))


# --- sending: one ticket, one order, never retried ---
class R:
    def __init__(self, code, d): self.status_code, self._d, self.text = code, d, str(d)
    def json(self): return self._d


sent, reply = [], None
def fake(method, path, body=None, extra=None, timeout=15, params=None):
    sent.append((method, path, body))
    if isinstance(reply, Exception): raise reply
    return reply
P.L._api = fake
def go(order, r):
    global reply
    reply = r; sent.clear()
    P.TICKETS["t"] = (time.time() + 60, order)
    out = P.place("t")
    assert bad(P.place, "t")
    assert sum(m == "POST" for m, *_ in sent) == 1
    return out
buy_no = b(False, True, 20, False)[0]
x = go(buy_no, R(200, {"id": "1", "executions": [{"lastShares": "10", "lastPx": {"value": "0.49"}, "commissionNotionalCollected": {"value": "0.17"}}]}))
assert x["status"] == "filled" and "at 51.0c" in x["text"] and "$0.17" in x["text"]
assert sent[0][1] == "/v1/orders" and sent[0][2]["synchronousExecution"] is True
assert go(buy_no, R(200, {"id": "1", "executions": [{"type": "EXECUTION_TYPE_NEW"}, {"type": "EXECUTION_TYPE_CANCELED"}]}))["status"] == "none"
assert go(buy_no, R(200, {"id": "1", "executions": [{"type": "EXECUTION_TYPE_NEW", "lastShares": "0"}]}))["status"] == "unknown"   # may still fill
assert go(buy_no, R(200, {"id": "1"}))["status"] == "unknown"        # no execution report: don't claim nothing filled
assert go(buy_no, requests.Timeout())["status"] == "unknown" and go(buy_no, R(503, {}))["status"] == "unknown"
assert go(buy_no, R(400, {"message": "no"}))["status"] == "rejected"
P.TICKETS["old"] = (time.time() - 1, buy_no); sent.clear()
assert bad(P.place, "old") and not sent
P.time.sleep = lambda s: None
os.environ.update(POLYMARKET_KEY_ID="x", POLYMARKET_SECRET_KEY="x")   # dummies: _api is fake
rest = b(True, True, 20, True)[0]
assert go(rest, R(200, {"id": "7", "orders": [{"id": "7"}]}))["status"] == "resting" and "synchronousExecution" not in sent[0][2]
assert go(rest, R(200, {"id": "7", "orders": []}))["status"] == "unknown"

# a sell can't use contracts already in an open sell order
P.gw = lambda path, **k: {"market": M} if path.startswith("/market/") else {"marketData": BOOK}
reply = R(200, {"positions": {"m": {"netPositionDecimal": "100"}}, "orders": [{"marketSlug": "m", "intent": "ORDER_INTENT_SELL_LONG", "leavesQuantity": 80}]})
sell = lambda n: P.quote({"slug": "m", "long": True, "buy": False, "amount": n})
assert bad(sell, 21) and sell(20)["ticket"] in P.TICKETS

# --- only the portal's own page can call it ---
srv = P.ThreadingHTTPServer(("127.0.0.1", 0), P.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url, ses = f"http://127.0.0.1:{srv.server_port}", requests.Session()
ses.trust_env = False
sent.clear()
assert ses.get(url).status_code == 200 and P.TOKEN in ses.get(url).text
assert ses.post(url + "/api/place", json={"ticket": "t"}).status_code == 403
assert ses.get(url, headers={"Host": "evil.com"}).status_code == 403
assert ses.post(url + "/api/place", json={"ticket": "t"}, headers={"X-Portal-Token": P.TOKEN}).status_code == 400
assert not sent
srv.shutdown()
print("portal: all checks pass")
