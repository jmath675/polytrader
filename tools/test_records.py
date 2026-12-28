"""python3 tools/test_records.py: the three record books copy the right bets, at the right limit, once. No network, no orders."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from backtest.records import records
from polytrader import config as C, run
from shared import api

# records: finished bets only, 90 days, by sport, shrunk by 30 zero bets
now = 1_000 * 86400
b = {"trader": "a", "title": "nba ml", "ts": now - 86400, "hours_before": 1., "known": 0, "us_5m": .5, "price": .5, "close": .53}
d = pd.DataFrame([b] * 30 + [{**b, "title": "nfl ml", "close": .47}] * 30 + [{**b, "ts": now - 3600, "close": .9}] * 9 + [{**b, "ts": now - 91 * 86400, "close": .9}] * 9
                 + [{**b, "known": now, "close": .9}] * 9)
r = records(d, now)
assert abs(r["a", "nba"] - 1.5) < 1e-6 and abs(r["a", "nfl"] + 1.5) < 1e-6 and len(r) == 2, r

# the fast check: the taker is listed first; one row alone is half a transaction
rows, api.time.sleep = [], lambda s: None
api.get = lambda *a, **k: {"data": rows}
assert api.quick_taker("0xA", "t0", "c") is None
rows += [{"transaction_hash": h, "proxy_wallet": w} for h, w in (("t1", "0xa"), ("t1", "0xb"), ("t2", "0xb"), ("t2", "0xa"), ("t3", "0xa"))]
assert [api.quick_taker("0xA", h, "c") for h in ("t1", "t2", "t3")] == [True, False, None]

EV = "nba-aaa-bbb-2030-01-01"
for slug, ok in ((EV, 1), (EV + "-spread-home-4pt5", 1), (EV + "-total-220pt5", 1), (EV + "-1h-total-110pt5", 1), (EV + "-ars", 1), (EV + "-draw", 1),
                 (EV + "-game1", 0), (EV + "-nrfi", 0), (EV + "-lebron-points-25pt5", 0), (EV + "-team-total-aaa-99pt5", 0), ("other", 0)):
    assert run.tested_market({"event_slug": EV, "slug": slug}) == bool(ok), slug

def play(book, trades, rec=1.2, age_d=0, taker=True, days_out=3, sport="nba"):
    """What the book sends to the real-order code: [(token, max price)]."""
    sent, bk = [], {"cash": 1e4, "fees": 0., "positions": {}, "pending": {}}
    run.load = lambda p, dflt=None: {"updated_ts": run.now_ts() - age_d * 86400, "slices": [{"wallet": "0xa", "name": "A", "sport": sport, "record": rec}]} if p.endswith("records.json") else dflt
    run.market_info = lambda c, s=None: {"category": "Sports", "fee_rate": .0695, "game_start": run.iso(run.now_ts() + int(days_out * 86400)) + ":00+00", "end_date": ""}
    run.api.quick_taker, run.api.is_taker_fill, run.log_fill = (lambda *a: taker), (lambda *a: None), (lambda *a: None)
    run.bench.record = run.pauses.record = lambda *a: None
    run.live_orders.buy = lambda pf, pid, base, slug, long, px, log, stake=None, max_px=None: sent.append((pid[4:], round(max_px, 4), stake))
    run._PF, watched = {"books": {book: bk}}, run.book_wallets(book, C.BOOKS[book])
    for i, (tok, px, ask) in enumerate(trades):
        run.us_match = lambda *a: (True, "m", str(ask)); run._us_pick[EV, EV, "X"] = ("us", True)
        run.handle(bk, book, C.BOOKS[book], "0xa", "A", {"side": "BUY", "token_id": tok, "condition_id": "c", "price": px, "size": 9, "timestamp": run.now_ts(),
                   "title": "A vs. B", "outcome": "X", "event_slug": EV, "slug": EV, "transaction_hash": str(i)})
    return sent, watched, bk

one = [("1", .50, .49)]
assert play("top_record", one)[0] == [("1", .49, None)]               # default flat stake, and never above 1c under their price
assert play("price_gap", one)[0] == [] and play("price_gap", [("1", .50, .48)])[0] == [("1", .48, None)]
assert play("top_record", [("1", .50, .495)])[0] == [] == play("top_record", [("1", .50, .44)])[0]   # not 1c cheaper; empty book
assert play("early_bets", one)[0] and not play("early_bets", one, days_out=.9)[0] and play("top_record", one, days_out=.9)[0]
assert not play("top_record", one, rec=.9)[0] and play("early_bets", one, rec=.9)[0]                  # each book's own record limit
assert not play("top_record", one, sport="nfl")[0]                                                    # a good record in another sport
assert not play("top_record", one, taker=False)[0]
assert not play("top_record", one, taker=None)[0] and len(run._PF["taker_wait"]) == 1                 # can't tell yet: asked again next cycle
assert play("top_record", [("1", .50, .50), ("1", .50, .45)])[0] == []                                # their later add is not copied
assert len(play("top_record", [("1", .50, .49), ("2", .50, .49)])[0]) == 1                            # one bet a game
assert play("top_record", one, age_d=16)[1] == {} and play("top_record", one)[1] == {"0xa": "A"}      # stale records: watch nobody
assert play("top_record", [("1", .90, .85), ("1", .50, .45)])[0] == []                                # first buy outside 15-85c: the add isn't it
play("top_record", [("1", .50, .49), ("1", .50, .49)], taker=None); assert len(run._PF["taker_wait"]) == 1   # an add doesn't jump the queue
def boom(*a): raise OSError("502")
_, _, bk = play("top_record", []); run.api.quick_taker = boom; run.us_match = lambda *a: (True, "m", "0.49")
t = {"side": "BUY", "token_id": "1", "condition_id": "c", "price": .5, "size": 9, "timestamp": run.now_ts(), "title": "A vs. B", "outcome": "X", "event_slug": EV, "slug": EV, "transaction_hash": "h"}
run.handle(bk, "top_record", C.BOOKS["top_record"], "0xa", "A", t); assert len(run._PF["taker_wait"]) == 1  # a failed lookup is retried, not lost

saves = []; run.save, run.api.quick_taker = (lambda p, o: saves.append(p)), (lambda *a: True)
run.live_orders.buy = lambda pf, pid, *a, **k: pf["books"].setdefault("real_dry", {"positions": {}})["positions"].update({pid: {}})
run._PF = {"books": {"top_record": bk}}; run.handle(bk, "top_record", C.BOOKS["top_record"], "0xa", "A", t); assert saves == [run.PORTFOLIO]   # a real fill is saved at once

# feed and poll: each trade once per book, and a trade the feed missed is still there for the poll
play("top_record", []); seen = []; run.handle = lambda bk, b, cfg, w, n, tr: seen.append((b, tr["transaction_hash"]))
pf = {"books": {b: {} for b in C.BOOKS}, "cursor": {f"{b}:0xa": 100 for b in C.BOOKS}}
late = {**t, "timestamp": 200, "transaction_hash": "late"}; run.drain_queue = lambda: [("0xa", late), ("0xa", late)]
run.live_trades(pf)
assert sorted(seen) == sorted((b, "late") for b in C.BOOKS) and set(pf["cursor"].values()) == {100}
assert not run.first_time(pf, "top_record:0xa", late) and run.first_time(pf, "top_record:0xa", {**late, "timestamp": 150, "transaction_hash": "missed"})
print("ok, record books")
