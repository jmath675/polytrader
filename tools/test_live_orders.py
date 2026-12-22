"""python3 tools/test_live_orders.py: real-money order math, caps, kill switch. No network, no keys: the order
endpoint is a fake, so nothing can reach Polymarket."""
import sys, os, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from polytrader import live_orders as L, config as C

# --- price/qty math: price.value is the YES price; NO buys round so we never pay above the trader ---
o, qty, pay, cost = L.build_buy("s", True, 0.5379, 0.001, 1, 10)
assert o["price"]["value"] == "0.5370" and o["intent"] == "ORDER_INTENT_BUY_LONG" and pay == 0.537
assert qty == 18 and cost <= 10 and o["tif"] == "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL"
o, qty, pay, cost = L.build_buy("s", False, 0.405, 0.01, 1, 10)
assert o["price"]["value"] == "0.6000" and o["intent"] == "ORDER_INTENT_BUY_SHORT" and abs(pay - 0.40) < 1e-9
assert L.build_buy("s", True, 0.995, 0.01, 1, 10)[0]["price"]["value"] == "0.9900"
assert L.build_buy("s", True, 0.005, 0.001, 1, 10) is None          # below 0.01
assert L.build_buy("s", True, 0.9, 0.01, 100, 10) is None           # min qty 100 > budget
assert L.build_sell("s", True, 0.433, 0.01, 5)["price"]["value"] == "0.4400"   # sell YES no lower than 0.433
s = L.build_sell("s", False, 0.38, 0.01, 5)                        # sell NO >= 0.38 = buy YES <= 0.62
assert s["price"]["value"] == "0.6200" and s["intent"] == "ORDER_INTENT_SELL_SHORT"

# --- would the IOC cross the book? ---
bbo = {"bestAsk": {"value": "0.55"}, "bestBid": {"value": "0.53"}}
buy = lambda long, q: L.build_buy("s", long, q, 0.01, 1, 10)[0]
assert L.fills_at(buy(True, 0.55), bbo) == 0.55 and L.fills_at(buy(True, 0.54), bbo) is None
assert abs(L.fills_at(buy(False, 0.47), bbo) - 0.47) < 1e-9 and L.fills_at(buy(False, 0.46), bbo) is None
assert L.fills_at(buy(True, 0.6), {"bestAsk": None}) is None

# --- caps ---
R = C.REAL
lg = {"days": {L._day(): {"spent": R["max_day_usd"] - 5, "orders": 1, "start_bot_pnl": 50}}}
assert "per-bet" in L.risk_block({}, 0, R["max_order_usd"] + 1, None)
assert "daily spend" in L.risk_block(lg, 0, 9, None)
assert L.risk_block(lg, 0, 4, 50) is None
assert L.risk_block(lg, 0, 4, 50 - R["day_loss_stop"] + 1) is None
assert "open bets" in L.risk_block({}, R["max_open_usd"] - 5, 9, None)
assert "down" in L.risk_block(lg, 0, 4, 50 - R["day_loss_stop"])
assert "orders today" in L.risk_block({"days": {L._day(): {"orders": R["max_orders_day"]}}}, 0, 4, None)

# --- end to end with fakes ---
tmp = tempfile.mkdtemp()
L.DIR, L.STOP, L.ORDERS = tmp, os.path.join(tmp, "STOP"), os.path.join(tmp, "orders.csv")
L.market = lambda slug: ({"status": "MARKET_STATUS_OPEN", "orderPriceMinTickSize": 0.01, "minimumTradeQty": 1}, bbo)
calls = []
def fake_api(method, path, body=None, extra=None, timeout=15, params=None):
    calls.append(path)
    if path == "/v1/account/balances":
        return type("R", (), {"status_code": 200, "json": lambda s: {"balances": [{"currentBalance": 2000, "assetNotional": 0, "buyingPower": 2000}]}})()
    if path == "/v1/order/preview":
        return type("R", (), {"status_code": 200, "text": ""})()
    raise requests.Timeout()   # the create call times out: outcome unknown
L._api = fake_api
fills = []
base = lambda ev: {"trader": "t", "title": "A vs B", "outcome": "A", "trader_price": 0.56, "condition_id": "c", "token_id": "tok",
                   "event_slug": ev, "time_utc": "2026-12-15 00:00:00", "market_slug": ev, "tx": "x"}

os.environ.pop("POLYMARKET_LIVE_TRADING", None)                     # dry run: no API calls at all
pf = {"books": {}}
L.buy(pf, "w:tok", base("g1"), "aec-g1", True, 0.55, fills.append)
assert calls == [] and "w:tok" in pf["books"]["real_dry"]["positions"] and fills[-1]["book"] == "real_dry"
assert pf["books"]["real_dry"]["positions"]["w:tok"]["shares"] == 25   # $15 stake at 0.55 + fee
L.buy(pf, "w:tok2", base("g1"), "aec-g1", False, 0.45, fills.append)  # same game again: skipped
assert len(pf["books"]["real_dry"]["positions"]) == 1
assert os.path.exists(os.path.join(tmp, "ledger_dry.json")) and not os.path.exists(os.path.join(tmp, "ledger.json"))

L.buy(pf, "w:tok3", base("g9"), "aec-g9", True, 0.55, fills.append, stake=12)   # a stake other than the default
assert pf["books"]["real_dry"]["positions"]["w:tok3"]["shares"] == 20

os.environ["POLYMARKET_LIVE_TRADING"] = "1"                         # live, with the fake order endpoint
L.buy(pf, "w:tok", base("g2"), "aec-g2", True, 0.55, fills.append)
assert calls[-1] == "/v1/orders" and os.path.exists(L.STOP), calls   # ambiguous result -> STOP, no retry
assert calls.count("/v1/orders") == 1 and not pf["books"]["real"]["positions"]
assert json.load(open(os.path.join(tmp, "ledger.json")))["days"][L._day()]["spent"] > 0   # counted before sending
n = len(calls)
L.buy(pf, "w:tok", base("g3"), "aec-g3", True, 0.55, fills.append)
assert len(calls) == n                                               # STOP blocks every later order
os.remove(L.STOP)

# live sell never sells more than the account holds
pf["books"]["real"]["positions"]["w:tok"] = {"trader": "t", "title": "A vs B", "us_slug": "aec-g2", "long": True, "shares": 18,
                                              "cost": 9.9, "fee": 0.1, "outcome": "A", "category": "sports", "condition_id": "c",
                                              "token_id": "tok", "event_slug": "g2"}
sent = []
L.held = lambda slug: 7.0
L.send = lambda order: sent.append(order) or ("FILLED", "id1", order["quantity"], 0.53, 0.01, "")
L.sell(pf, "w:tok", 1.0, 0.54, "tx1", fills.append)
assert sent[-1]["quantity"] == 7.0 and sent[-1]["intent"] == "ORDER_INTENT_SELL_LONG"
L.sell(pf, "w:tok", 1.0, 0.54, "tx1", fills.append)                 # same trader sell seen from a 2nd book: once only
assert len(sent) == 1
import copy
p0 = {"trader": "a", "title": "t", "outcome": "o", "category": "c", "us_slug": "s", "shares": 8.0, "cost": 4.0, "fee": 0.1, "long": True,
      "condition_id": "c", "token_id": "tok", "event_slug": "e"}
pf["books"][L.book_name()]["positions"]["w:tok"] = copy.deepcopy(p0)
for tx in ("txA", "txB", "txA", "txB"):   # two paper books replay the same two half sells
    L.sell(pf, "w:tok", 0.5, 0.54, tx, fills.append)
assert len(sent) == 3 and [s["quantity"] for s in sent[1:]] == [4.0, 2.0], sent[1:]

# account split: manual trades = account P&L minus the bot's P&L; deposits paged, only completed ones count
acts = [{"activities": [{"type": "ACTIVITY_TYPE_ACCOUNT_DEPOSIT", "accountBalanceChange": {"status": "ACCOUNT_BALANCE_CHANGE_STATUS_COMPLETED", "amount": {"value": "2000"}}},
                        {"type": "ACTIVITY_TYPE_ACCOUNT_DEPOSIT", "accountBalanceChange": {"status": "ACCOUNT_BALANCE_CHANGE_STATUS_REJECTED", "amount": {"value": "500"}}}],
         "nextCursor": "c2", "eof": False},
        {"activities": [{"type": "ACTIVITY_TYPE_ACCOUNT_WITHDRAWAL", "accountBalanceChange": {"status": "ACCOUNT_BALANCE_CHANGE_STATUS_COMPLETED", "amount": {"value": "100"}}}],
         "nextCursor": "", "eof": True}]
def split_api(method, path, body=None, extra=None, timeout=15, params=None):
    if path == "/v1/account/balances":
        return type("R", (), {"json": lambda s: {"balances": [{"currentBalance": 1950, "assetNotional": 30, "buyingPower": 1900}]}})()
    page = acts[1] if (params or {}).get("cursor") == "c2" else acts[0]
    return type("R", (), {"json": lambda s: page})()
L._api = split_api
L.bot_open_value = lambda bk: 20.0
sp = L.account_split({"cash": 1990.0, "start_cash": 2000, "positions": {}})
assert sp == {"value": 1980.0, "deposits": 1900.0, "pnl": 80.0, "bot_pnl": 10.0, "manual_pnl": 70.0}, sp
os.environ.pop("POLYMARKET_LIVE_TRADING")
assert L.account_split({}) is None                                   # dry run: no account
print("ok")
