"""python3 tools/test_live_orders.py: real-money order math, caps, kill switch. No network, no keys: the order
endpoint is a fake, so nothing can reach Polymarket."""
import sys, os, tempfile, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import requests
from polytrader import live_orders as L, config as C
import time
WAITS = []; L.time = type('Clock', (), {'time': staticmethod(time.time), 'sleep': staticmethod(WAITS.append)})   # no real waiting between fake orders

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
assert C.NEW_REAL_BUYS is True   # Dec 28: Josh turned real copying back on ("make the strategies live")
C.NEW_REAL_BUYS = False
L.buy(pf, "w:tok", base("g1"), "aec-g1", True, 0.55, fills.append)
assert not fills and not os.path.exists(L.ORDERS), "no order, not even a logged one"
C.NEW_REAL_BUYS = True   # the rest checks the order code itself
L.buy(pf, "w:tok", base("g1"), "aec-g1", True, 0.55, fills.append)
assert calls == [] and "w:tok" in pf["books"]["real_dry"]["positions"] and fills[-1]["book"] == "real_dry"
assert pf["books"]["real_dry"]["positions"]["w:tok"]["shares"] == 25   # $15 stake at 0.55 + fee
L.buy(pf, "w:tok2", base("g1"), "aec-g1", False, 0.45, fills.append)  # same game again: skipped
assert len(pf["books"]["real_dry"]["positions"]) == 1
assert os.path.exists(os.path.join(tmp, "ledger_dry.json")) and not os.path.exists(os.path.join(tmp, "ledger.json"))

# strategy stop: one bet counts for each strategy that picked it, and only the strategy that is down stops
from polytrader import run
sp, by = {"books": {}}, lambda ev, s: {**base(ev), "book": s}
L.buy(sp, "w:a", by("s1", "x"), "aec-s1", True, 0.55, fills.append); L.buy(sp, "w2:a", by("s1", "y"), "aec-s1", True, 0.55, fills.append)   # y: the same bet through another bettor
L.buy(sp, "w:other", {**by("s1", "z"), "token_id": "no"}, "aec-s1", False, 0.45, fills.append)   # the other side of a held game isn't z's bet
sb = sp["books"]["real_dry"]; assert len(sb["positions"]) == 1 and sb["positions"]["w:a"]["strategies"] == ["x", "y"]
run.log_fill = run.cashout.on_settle = lambda *a: None
lost = sb["positions"]["w:a"]["cost"] + sb["positions"]["w:a"]["fee"]
run.settle(sb, "real_dry", "w:a", sb["positions"]["w:a"], {"closed": True, "clobTokenIds": json.dumps([sb["positions"]["w:a"]["token_id"], "no"]), "outcomePrices": '["0", "1"]'})
assert abs(sb["by_strategy"]["x"] + lost) < 1e-9 and sb["by_strategy"]["x"] == sb["by_strategy"]["y"] and not sb["positions"]
sb["by_strategy"].update(x=-R["strategy_stop"], y=1 - R["strategy_stop"])
L.buy(sp, "w:b", by("s2", "x"), "aec-s2", True, 0.55, fills.append); assert not sb["positions"]
L.buy(sp, "w:b", by("s2", "y"), "aec-s2", True, 0.55, fills.append); assert len(sb["positions"]) == 1

L.buy(pf, "w:tok3", base("g9"), "aec-g9", True, 0.55, fills.append, stake=12)   # a stake other than the default
assert pf["books"]["real_dry"]["positions"]["w:tok3"]["shares"] == 20

# health monitor: needs 20 buys, judges the last 20, stops above 1c, then starts over
hb = {}
for x in [5.0] + [1.0] * 19: assert not os.path.exists(L.STOP); L.check_health(hb, x)
assert os.path.exists(L.STOP) and hb["slips"] == []; os.remove(L.STOP)                 # average 1.2c
for x in [5.0] * 19: L.check_health(hb, x)
assert not os.path.exists(L.STOP); hb["slips"] = [9.0] + [1.0] * 19; L.check_health(hb, 1.0)
assert not os.path.exists(L.STOP) and hb["slips"] == [1.0] * 20                        # exactly 1c is fine, and the old 9c is out of the window
assert "slips" not in pf["books"]["real_dry"]                                          # dry-run fills don't count

os.environ["POLYMARKET_LIVE_TRADING"] = "1"                         # live, with the fake order endpoint
L.buy(pf, "w:tok", base("g2"), "aec-g2", True, 0.55, fills.append)
assert calls[-1] == "/v1/orders" and os.path.exists(L.STOP), calls   # ambiguous result -> STOP, no retry
assert calls.count("/v1/orders") == 1 and not pf["books"]["real"]["positions"]
assert json.load(open(os.path.join(tmp, "ledger.json")))["days"][L._day()]["spent"] > 0   # counted before sending
n = len(calls)
L.buy(pf, "w:tok", base("g3"), "aec-g3", True, 0.55, fills.append)
assert len(calls) == n                                               # STOP blocks every later order
os.remove(L.STOP)

# an accepted order whose reply can't be read is an unknown bet, so it stops everything too (Dec 27)
timeout_api = L._api
def junk_api(method, path, *a, **k):
    if path != "/v1/orders": return timeout_api(method, path, *a, **k)
    r = requests.Response(); r.status_code, r._content = 200, junk
    return r
L._api = junk_api
for junk in (b"<html>", b'{"id": "x", "executions": [{"lastShares": "5"}]}'):
    L.buy(pf, "w:tok", base("g4"), "aec-g4", True, 0.55, fills.append)
    assert os.path.exists(L.STOP) and not pf["books"]["real"]["positions"], junk
    os.remove(L.STOP)
L._api = timeout_api
_send = L.send; L.send = lambda order: ("FILLED", "id0", order["quantity"], 0.57, 0.01, "")   # a real fill reaches the monitor
pf["books"]["real"]["slips"] = [1.0] * 19
L.buy(pf, "w:tokh", {**base("g5"), "trader_price": 0.58}, "aec-g5", True, 0.55, fills.append)
assert "w:tokh" in pf["books"]["real"]["positions"] and "health check" in open(L.STOP).read()   # 2c worse: the bet is recorded, then all orders stop
os.remove(L.STOP); del pf["books"]["real"]["positions"]["w:tokh"]; L.send = _send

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
L.held = lambda slug: 1000.0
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

# --- real bets follow their trader's sells, whoever is a live pick now ---
T = lambda side, size, ts, tx, px=0.5, tok="tok": {"side": side, "size": str(size), "timestamp": ts, "transaction_hash": tx, "price": px, "token_id": tok}
assert L.kept([T("BUY", 100, 1, "a")], 100) == 1
assert L.kept([T("BUY", 100, 1, "a"), T("SELL", 25, 2, "b"), T("SELL", 25, 3, "c")], 50) == 0.5      # two steps, half left
assert L.kept([T("BUY", 100, 1, "a"), T("SELL", 50, 2, "b"), T("BUY", 200, 3, "c")], 250) == 0.5     # adding later is not selling
assert L.kept([T("SELL", 40, 1, "z"), T("BUY", 100, 1, "a")], 100) == 1                              # sold before our copy
assert L.kept([T("BUY", 100, 1, "a"), T("SELL", 99.5, 2, "b")], 0.5) == 0                            # dust left = all sold
assert L.kept([T("BUY", 100, 1, "a"), T("SELL", 5, 2, "b"), T("BUY", 200, 3, "c")], 95) is None         # last buy not in the size yet
assert L.kept([T("BUY", 100, 1, "a"), T("SELL", 25, 2, "b")], 0) is None                             # empty answer: not a full exit
op = "2026-12-15 00:00"; t0 = int(L._opened({"opened_utc": op}))
trades, now_size, polls = [T("BUY", 100, t0 + 5, "b1")], [100.0], []
class FakeApi:
    @staticmethod
    def activity_since(w, since): polls.append(w); assert since < t0; return list(trades)
    @staticmethod
    def position_size(w, c, t): return now_size[0]
L.api = FakeApi
L.held = lambda slug: 1000.0
pos = lambda: {**copy.deepcopy(p0), "wallet": "0xDropped", "opened_utc": op, "shares": 20.0}
bk = pf["books"][L.book_name()]; bk["positions"] = {"0xDropped:tok": pos()}
os.environ["POLYMARKET_LIVE_TRADING"] = "1"
bk = pf["books"]["real"]; bk["positions"] = {"0xDropped:tok": pos()}
sent.clear()
L.follow_sells(pf, fills.append); assert not sent                                                     # no sells yet
trades.append(T("SELL", 50, t0 + 60, "s1")); now_size[0] = 100.0                                      # position data still lags the sale
L.follow_sells(pf, fills.append); q1 = sent[-1]["quantity"]; assert 0 < q1 < 10                       # sells too little, never too much
now_size[0] = 50.0
L.follow_sells(pf, fills.append); assert sum(s["quantity"] for s in sent) == 10                       # next cycle makes it half
L.follow_sells(pf, fills.append); assert sum(s["quantity"] for s in sent) == 10                       # nothing new: no order
open(L.STOP, "w").close(); trades.append(T("SELL", 50, t0 + 90, "s2")); now_size[0] = 0.0
L.follow_sells(pf, fills.append); assert sum(s["quantity"] for s in sent) == 10                       # STOP holds it back
os.remove(L.STOP)
good, L.held = L.held, lambda slug: (_ for _ in ()).throw(requests.Timeout())
L.follow_sells(pf, fills.append); assert bk["positions"]["0xDropped:tok"]["gone"]                    # size 0 seen once: wait
L.follow_sells(pf, fills.append); assert "0xDropped:tok" in bk["positions"]                           # account read failed: retried
L.held = good
L.follow_sells(pf, fills.append); assert sum(s["quantity"] for s in sent) == 20 and not bk["positions"]
bk["positions"] = {"0xDropped:tok": pos()}; sent.clear(); L.held = lambda slug: 10.0                  # crash: half already sold, not saved
L.sell(pf, "0xDropped:tok", 0.5, 0.54, "again", fills.append); assert not sent
L.held = good
bk["positions"] = {"0xDropped:tok": pos()}; trades[:] = trades[:1]; polls.clear(); sent.clear(); now_size[0] = 0.0
L.follow_sells(pf, fills.append, [("0xother", T("SELL", 1, t0 + 9, "q0"))]); assert not polls and not sent   # live feed: only that wallet
feed = [("0xdropped", T("SELL", 100, t0 + 9, "q1"))]
L.follow_sells(pf, fills.append, feed); assert not sent
L.follow_sells(pf, fills.append, feed); assert sent[-1]["quantity"] == 20                             # seen on the feed first
import time as _t
bk["positions"] = {"0xDropped:tok": pos()}; sent.clear(); now_size[0] = 950.0                         # held before us, sold 50, just bought 900
trades[:] = [T("BUY", 100, t0 + 5, "b1"), T("SELL", 50, t0 + 60, "s1"), T("BUY", 900, int(_t.time()) - 30, "b2")]
L.follow_sells(pf, fills.append); assert not sent                                                     # waits for the size to catch up
os.environ.pop("POLYMARKET_LIVE_TRADING")
assert WAITS and max(WAITS) <= C.REAL["min_gap_s"]                                                    # orders are spaced out
print("follow sells ok")
