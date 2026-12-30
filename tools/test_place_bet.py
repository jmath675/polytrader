"""python3 tools/test_place_bet.py: Josh's own bets. The Action's order math, guards and one-send rule, and the bet page's
labels, plain-word matching and agreement with the Action. No network, no keys: the order endpoint is a fake."""
import json, os, random, re, subprocess, sys, time
from datetime import datetime, timezone
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import requests
from polytrader import place_bet as P

M = {"slug": "m", "orderPriceMinTickSize": 0.001, "minimumTradeQty": 0.01, "status": "MARKET_STATUS_OPEN", "gameStartTime": "2099-01-03T01:00:00Z"}
req = lambda action="buy", side="yes", price=.53, amount=20.0, rest=False: dict(action=action, side=side, price=price, amount=amount, rest=rest)


def bad(f, *a, **k):
    try:
        f(*a, **k)
    except P.Bad as e:
        return str(e)


# --- order math: the price sent is always the YES price, a buy never costs more than asked ---
o = P.build(M, req())
assert o["intent"] == "ORDER_INTENT_BUY_LONG" and o["price"]["value"] == "0.5300" and o["tif"].endswith("IMMEDIATE_OR_CANCEL")
assert o["quantity"] * (.53 + .0695 * .53 * .47) <= 20 and o["manualOrderIndicator"].endswith("_MANUAL") and "participateDontInitiate" not in o
o = P.build(M, req(side="no", price=.51))
assert o["intent"] == "ORDER_INTENT_BUY_SHORT" and o["price"]["value"] == "0.4900"
o = P.build(M, req(price=.5, rest=True))
assert o["quantity"] == 40 and o["participateDontInitiate"] is True and o["tif"].endswith("GOOD_TILL_DATE") and o["goodTillTime"] == M["gameStartTime"]
assert P.build({**M, "gameStartTime": "2020-01-01T00:00:00Z"}, req(rest=True))["tif"].endswith("GOOD_TILL_CANCEL")
o = P.build(M, req("sell", "no", .47, None), held=30)
assert o["intent"] == "ORDER_INTENT_SELL_SHORT" and o["price"]["value"] == "0.5300" and o["quantity"] == 30
assert bad(P.build, M, req("sell", amount=31.0), held=30) and bad(P.build, M, req("sell", amount=None), held=0)
nan = float("nan")
assert all(bad(P.build, M, req(amount=x)) for x in (0, -5, nan, float("inf"), None, .001)) and all(bad(P.build, M, req(price=x)) for x in (nan, 1.2, 0))

# --- requests: old, re-run or odd ones are refused ---
env = lambda **k: {"BET_ACTION": "buy", "BET_MARKET": "m", "BET_SIDE": "no", "BET_PRICE": "0.51", "BET_AMOUNT": "20", "BET_REST": "false",
                   "BET_SENT_AT": str(int(time.time())), "GITHUB_RUN_ATTEMPT": "1", **k}
assert P.parse(env()) == dict(action="buy", market="m", side="no", price=.51, amount=20.0, rest=False, sent_at=P.parse(env())["sent_at"])
assert "re-run" in bad(P.parse, env(GITHUB_RUN_ATTEMPT="2")) and "too long" in bad(P.parse, env(BET_SENT_AT=str(time.time() - 200)))
assert all(bad(P.parse, env(**k)) for k in ({"BET_MARKET": "../x"}, {"BET_SIDE": "Yes"}, {"BET_AMOUNT": "x"}, {"BET_SENT_AT": ""}, {"BET_SENT_AT": "nan"}))


# --- sending: once, never retried, and never "nothing happened" unless Polymarket said so ---
class R:
    def __init__(self, code, d): self.status_code, self._d, self.text = code, d, json.dumps(d)
    def json(self): return self._d


posts, create, held, orders = [], None, "0", []
def fake(method, path, body=None, extra=None, timeout=15, params=None):
    if path == "/v1/orders":
        posts.append(body)
        if isinstance(create, Exception): raise create
        return create
    if path.endswith("/open"): return R(200, {"orders": orders})
    if path.endswith("/positions"): return R(200, {"positions": {"m": {"netPositionDecimal": held}}})
    return R(200, {})
P.L._api, P.L.market, P.time.sleep = fake, lambda s: (M, {}), lambda s: None
def go(reply, **k):
    global create
    create = reply; posts.clear()
    out = P.run(env(**k))
    assert len(posts) == 1
    return out
fill = {"type": "EXECUTION_TYPE_FILL", "lastShares": "10", "lastPx": {"value": "0.49"}, "commissionNotionalCollected": {"value": "0.17"}}
assert go(R(200, {"id": "1", "executions": [{"type": "EXECUTION_TYPE_NEW"}, fill]})).startswith("Filled 10 of ") and "at 51.0c. Fee $0.17" in go(R(200, {"id": "1", "executions": [fill]}))
assert go(R(200, {"id": "1", "executions": [fill]})).endswith("Total cost $5.27. Pays $10.00 if it wins.")
assert go(R(200, {"id": "1", "executions": [{**fill, "lastShares": "1234567.8"}]})).startswith("Filled 1234567.8 of ")
assert posts[0]["synchronousExecution"] is True and posts[0]["price"]["value"] == "0.4900"
assert "Nothing filled" in go(R(200, {"id": "1", "executions": [{"type": "EXECUTION_TYPE_CANCELED"}]}))
for r in (R(200, {"id": "1"}), R(200, {"id": "1", "executions": [{"type": "EXECUTION_TYPE_NEW"}]}), R(503, {}), requests.Timeout(), R(200, {"executions": [{"lastShares": "5"}]})):
    assert go(r) == P.UNKNOWN
assert go(R(400, {"message": "no"})).startswith("Not placed")
orders = [{"id": "7", "marketSlug": "m", "intent": "ORDER_INTENT_SELL_LONG", "leavesQuantity": 80}]
assert go(R(200, {"id": "7"}), BET_REST="true").startswith("Resting") and "synchronousExecution" not in posts[0]
assert "either filled or was rejected" in go(R(200, {"id": "8"}), BET_REST="true")
held = "100"   # 80 of the 100 are already up for sale
posts.clear()
assert "have 20 contracts" in bad(P.run, env(BET_ACTION="sell", BET_SIDE="yes", BET_AMOUNT="21")) and not posts
go(R(200, {"id": "1", "executions": [fill]}), BET_ACTION="sell", BET_SIDE="yes", BET_AMOUNT="")
assert posts[0]["quantity"] == 20

orders = [{"id": str(i), "marketSlug": "m", "intent": "x"} for i in range(3)]
P.L._api = lambda m, path, *a, **k: R(400, {}) if path == "/v1/order/1/cancel" else fake(m, path)
assert P.run(env(BET_ACTION="cancel")).startswith("Cancel sent for 2 of 3")

# --- the bet page ---
side = lambda d, lg, team=None: {"description": d, "long": lg, "team": {"name": team} if team else None, "quote": {"value": "0.5"}}
mk = lambda slug, title, typ, a, b: {**M, "slug": slug, "title": title, "sportsMarketType": typ, "marketSides": [a, b]}
KC, LAC = "Kansas City Chiefs", "Los Angeles Chargers"
EV = [{"title": "KC Chiefs vs. LA Chargers", "slug": "g", "startTime": "2099-01-03", "markets": [
    mk("ml", "KC Chiefs vs LA Chargers", "football_team_full_game_winner", side("Chiefs", True, KC), side("Chargers", False, LAC)),
    mk("sp", "Los Angeles Chargers wins by over 1.5 points", "football_team_full_game_spread", side("+1.50", True, KC), side("-1.50", False, LAC)),
    mk("sp1", "Los Angeles Chargers wins by over 1.5 points in 1st half", "football_team_first_half_spread", side("+1.50", True, KC), side("-1.50", False, LAC)),
    mk("tot", "Over 44.5 total points", "football_team_full_game_total", side("Over", True), side("Under", False)),
    mk("prop", "Patrick Mahomes 250+ passing yards", "football_player_passing_yards", side("Yes", True, KC), side("No", False, KC))]}]
random.seed(1)
px = lambda p, q: {"px": {"value": f"{p:.3f}"}, "qty": str(q)}
cases = []
for _ in range(400):
    mid = random.uniform(.06, .94)
    bk = {"bids": [px(mid - .001 * i - .001, random.choice([.01, 5, 80])) for i in range(1, 30)], "offers": [px(mid + .001 * i + .001, random.choice([.01, 5, 80])) for i in range(1, 30)]}
    cases.append([bk, {"long": random.random() < .5, "buy": random.random() < .5, "rest": random.random() < .3, "amount": round(random.uniform(1, 100), 2)}])
JS = """
const fs=require('fs'),inp=JSON.parse(fs.readFileSync(0));eval(inp.core+`;globalThis.X={sideLabel,heading,parseBet,matches,build,addBet,toSend,mostCost,flip,verdict}`);
const adds=[];let T=[];for(const g of ["a","b","a",..."cdefghijk"]){try{T=X.addBet(T,{slug:g});adds.push(T.length)}catch(e){adds.push(0)}}
const top=t=>{const b=X.parseBet(t),m=X.matches(inp.ev,b);return [b,m.map(x=>x.slug+'|'+x.label)]};
const bs=inp.cases.filter(([k,b])=>b.buy).map(([k,b])=>[X.build(inp.ev[0].markets[0],k,b),b]);
const pk=X.matches(inp.ev,X.parseBet("chiefs +1.5"))[0],f=X.flip({...pk,buy:true,amount:"25",limit:"52"},false);
console.log(JSON.stringify({verdict:inp.lines.map(t=>X.verdict(t)),cancel:["Cancel sent for 2 of 2","Cancel sent for 0 of 2","Cancel sent for 0 of 0","Nothing was sent. Polymarket said (500)"].map(t=>X.verdict(t,true)[0].slice(0,9)),flip:[pk.long,f.long,f.label,f.slug===pk.slug,f.amount,f.limit,X.flip({...pk,buy:false,amount:"9",limit:""},false).amount],adds,cost:bs.map(([r,b])=>[X.mostCost([r]),r.total,b.amount]),send:X.toSend(bs[0][0],' 12.5 '),all:X.toSend({...bs[0][0],buy:false,all:true},'').amount,typed:inp.typed.map(top),built:inp.cases.map(([k,b])=>{const m=inp.ev[0].markets[0];try{return X.build(m,k,b)}catch(e){return {err:e.message}}})}))"""
html = open(os.path.join(ROOT, "polytrader", "bet.html"), encoding="utf-8").read()
core = re.search(r'<script id="core">(.*?)</script>', html, re.S)[1]
TYPED = ["Chiefs +1.5 $25", "chargers -1.5 at 52.5c $10", "over 44.5 chiefs $20", "u44.5 chargers", "sell chiefs ml $20", "chiefs", "mahomes 250+ passing yards $5 rest", "chiefs 1h +1.5", "chiefs -9.5"]
LINES = ["Filled 10 of 10 contracts at 51c.", "Filled 5 of 10 contracts at 51c.", "Resting: 10 contracts are up at your price.", P.UNKNOWN,
         "Sent, but it isn't in your open orders.", "GitHub didn't report a result.", "Nothing filled, so no money moved.", "Not placed. Polymarket said (400): Filled"]
p = subprocess.run(["node", "-e", JS], input=json.dumps({"core": core, "ev": EV, "typed": TYPED, "lines": LINES, "cases": cases}), capture_output=True, text=True)
assert p.returncode == 0, p.stderr[-800:]
out = json.loads(p.stdout)
first = [m[0] if m else None for _, m in out["typed"]]
assert first == ["sp|Kansas City Chiefs +1.5", "sp|Los Angeles Chargers -1.5", "tot|Over", "tot|Under", "ml|Chiefs", "ml|Chiefs", "prop|Yes", "sp1|Kansas City Chiefs +1.5", None], first
b = [x for x, _ in out["typed"]]
assert b[0]["amount"] == "25" and b[1]["limit"] == "52.5" and b[1]["amount"] == "10" and b[4]["buy"] is False and b[4]["amount"] == "" and b[6]["rest"] is True and b[2]["query"] == "chiefs"
assert "Los Angeles Chargers -1.5" not in str(out["typed"][0][1])   # never offers the other side of the line
n = 0
for (bk, c), r in zip(cases, out["built"]):   # what the page shows is what the Action sends
    if "err" in r:
        continue
    o = P.build(M, req("buy" if c["buy"] else "sell", "yes" if c["long"] else "no", float(f"{r['limit']:.4f}"), c["amount"], c["rest"]), held=1e6)
    yes = float(o["price"]["value"])
    assert abs((yes if c["long"] else 1 - yes) - r["limit"]) < 1e-6 and abs(o["quantity"] - r["qty"]) < 1e-6, (c, r, o)
    if c["buy"]:
        assert r["total"] <= c["amount"] + .005
    n += 1
assert n > 300, n
assert [v[1] for v in out["verdict"]] == ["good", "warn", "warn", "bad", "bad", "bad", "bad", "bad"]   # only a full fill is confirmed
assert [v[0][:9] for v in out["verdict"][3:]] == ["Not confi"] * 3 + ["Not place"] * 2
assert out["cancel"] == ["Cancel se", "Not all c", "No restin", "Not cance"], out["cancel"]
# switching sides keeps the market and the dollars, and drops the price typed for the first side
assert out["flip"] == [True, False, "Los Angeles Chargers -1.5", True, "25", "", ""], out["flip"]
# ticket: one bet a market, 10 at most, and the total shown is never less than what the bets can cost
assert out["adds"] == [1, 2, 0, 3, 4, 5, 6, 7, 8, 9, 10, 0], out["adds"]
assert all(total <= most + 1e-9 and most <= amount + 1e-6 for most, total, amount in out["cost"])
s = out["send"]
assert P.parse(env(**{f"BET_{k.upper()}": v for k, v in s.items()}))["amount"] == 12.5 and s["action"] == "buy" and out["all"] == ""
big = P.build(M, req(amount=2500.0))["quantity"]   # no dollar cap, and still never over the amount asked
assert 2499 < big * (.53 + .0695 * .53 * .47) <= 2500
print(f"place_bet: all checks pass ({n} page orders match the Action)")
