"""python3 tools/test_gap_model.py: the gap_usgate paper book (edge math, both-price check, stake caps, never real money). No network."""
import datetime as dt, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader import config as C, gap_model as G, run

W, EV = "0xabcdef0123456789", "nba-a-b-2030-01-01"
G._model = {"beta": {"base": 0, "skill": 1, "pre": 0, "gap": .5, "spr": 0}, "skills": {W: {"nba": .02}}}

# edge: mid 49.5c, gap 2.5c, expected move 2 + 1.25 = 3.25c; at a 50c ask minus 0.5c half spread minus 1.7375c fee
ev, _ = G.edge(.02, .52, (.5, .51), (.5, .51), .5)
assert abs(ev - (.0325 - .005 - .0695 * .25)) < 1e-9
assert G.edge(.02, .52, (.5, .51), (.5, .51), .515)[0] is None      # worth it at 30s, not any more
assert G.edge(.02, .52, (.53, .48), (.53, .48), .5)[0] is None        # cheap now, but not worth it at 30s: it fell for a reason
assert G.edge(.5, .52, (.5, .51), (.5, .56), .5)[0] is None         # 6c wide book
assert G.edge(.5, .52, (.5, .51), (.5, .51), .44)[0] is None        # a 6c cheaper ask is a fake quote

# stake: half Kelly, 3% a game, 15% a day, half after a 20% drop, never more than the cash
bk = lambda **k: {"cash": 2000., "positions": {}, **k}
t = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc)
assert abs(G.stake(bk(), .01, .5, t) - .5 * .01 / (.5 - .0695 * .25) * 2000) < 1e-9
assert G.stake(bk(), .5, .5, t) == 60 and G.stake(bk(cash=1500., peak=2000.), .5, .5, t) == 22.5
assert G.stake(bk(day=["2030-01-01", 290.]), .5, .5, t) == 10 and G.stake(bk(day=["2029-12-31", 300.]), .5, .5, t) == 60
assert G.stake(bk(cash=5., positions={"x": {"cost": 1900., "fee": 95.}}), .5, .5, t) == 5

# prices around the trade: the last minute at or before each moment, our side first
G.api.get = lambda *a: {"history": [{"timestamp": s, "longPrice": p, "shortPrice": 1.01 - p} for s, p in ((900, .4), (960, .45), (1020, .5), (1080, .6))]}
b, th = G.past_asks("m", True, 1010)
assert b == [.4, .61] and abs(th[0] - .5) < 1e-9 and G.past_asks("m", False, 1010)[1][1] == .5

# through the bot: one moneyline a game, waits for the 30s price, holds through the trader's sell, never sends a real order
cfg, real, log = C.BOOKS["gap_usgate"], [], []
assert "gap_usgate" not in C.LIVE_BOOKS and run.book_wallets("gap_usgate", cfg) == {W: W[:10]}
run.market_info = lambda c, s=None: {"category": "Sports", "fee_rate": .0695, "game_start": "2030-01-01T00:00:00Z", "end_date": ""}
run.us_match = lambda *a: (True, "m", "0.50"); run._us_pick[(EV, EV, "A")] = ("us", True)
run.api.is_taker_fill, run.api.holds_other_side, run.log_fill = (lambda *a: True), (lambda *a: False), log.append
run.bench.record = run.pauses.record = lambda *a: None
run.live_orders.buy = lambda *a, **k: real.append(a)
G.past_asks, G.ask_now = (lambda *a: ([.5, .51], [.5, .51])), (lambda *a: .5)
book = {"cash": 2000., "fees": 0., "realized_pnl": 0., "positions": {}, "pending": {}}; run._PF = {"books": {"gap_usgate": book}}
def trade(token, age, slug=EV, side="BUY"):
    run.handle(book, "gap_usgate", cfg, W, "T", {"side": side, "token_id": token, "condition_id": "c", "price": .52, "size": 9, "title": "A vs. B",
               "timestamp": run.now_ts() - age, "outcome": "A", "event_slug": EV, "slug": slug, "transaction_hash": token})
trade("1", 5); assert not book["positions"] and len(run._PF["taker_wait"]) == 1
trade("2", 90, EV + "-total-220pt5"); assert not book["positions"]
good, G.ask_now = G.ask_now, lambda *a: 1 / 0
run._PF["taker_wait"] = {}; trade("1", 90); assert not book["positions"] and len(run._PF["taker_wait"]) == 1   # failed lookup: kept for a retry
G.ask_now = lambda *a: .515; trade("0", 90); G.ask_now = good
trade("0", 60); assert not book["positions"]   # first buy wasn't worth it, so their later add isn't copied
trade("1", 90); trade("3", 90)
p, = book["positions"].values()
assert abs(p["cost"] + p["fee"] - 2000 * .5 * ev / (.5 - .0695 * .25)) < 1e-6 and abs(book["day"][1] - p["cost"] - p["fee"]) < 1e-9
trade("1", 10, side="SELL"); assert len(book["positions"]) == 1 and not real
print("gap model ok")
