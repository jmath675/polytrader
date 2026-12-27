"""python3 tools/test_backtest.py: backtest engine math (fee, gate, no look-ahead, pause rule)."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from backtest import engine as E

assert abs(E.copy_roi(0.5, 1.0) - (1 / (0.5 + 0.0695 * 0.25) - 1)) < 1e-12 and E.copy_roi(0.4, 0.0) == -1
W = int(pd.Timestamp("2026-10-05", tz="UTC").timestamp()); H = 3600; WK = pd.DatetimeIndex([pd.Timestamp("2026-10-05", tz="UTC")])
rows = [  # trader, ts, price, ask30, payout, hours_before
    ("a", W - 10 * 86400, 0.50, 0.50, 1.0, 1),    # past win, settled before W
    ("a", W - 2 * H, 0.50, 0.50, 0.0, 1),          # past loss, settles at W + 3h: must NOT count at W
    ("a", W + H, 0.50, 0.55, 1.0, 1),              # ask above price: gated out
    ("a", W + H, 0.60, 0.50, 1.0, 1),              # ask 10c under the price: empty-book quote, dropped
    ("a", W + 2 * H, 0.50, 0.49, 1.0, 0.1),        # placed 6 min before game
    ("a", W + 4 * H, 0.50, 0.49, 0.0, 2),     # placed after the W+3h loss settled
    ("b", W - 10 * 86400, 0.50, 0.50, 0.0, 1),
    ("b", W + H, 0.50, 0.50, 1.0, 2)]
df = pd.DataFrame(rows, columns=["trader", "ts", "price", "us_ask30", "payout", "hours_before"])
df["us_ask60"], df["clv_c"], df["title"], df["event"] = df.us_ask30, 0.0, "nba ml", 0
df.to_csv("/tmp/bt_test.csv.gz", index=False)
# file membership is not known early: a pair reaches POOL_N bets on its 3rd bet here, one spread too thin never does
kn = pd.DataFrame({"trader": ["a"] * 5 + ["b"] * 3, "title": ["nba ml"] * 4 + ["nfl ml"] + ["nba ml"] * 3,
                   "ts": [d * 86400 for d in (3, 1, 2, 9, 4, 0, 100, 200)]})
E.POOL_N = 3; assert list(E.known_since(kn)) == [3 * 86400] * 4 + [float("inf")] * 4
wf = E.pd.DataFrame({"trader": "a", "title": "nba ml", "ts": [W - 5 * H, W - 4 * H, W + H, W + 2 * H], "settled": [W - 2, W - 1, W + 3 * H, W + 4 * H], "roi": 1., "ask": .5, "clv_c": 0.})
wf["known"] = E.known_since(wf)
assert len(E.walk_forward(wf, lambda s: ["a"], weeks=WK)[0]) == 2 and not len(E.walk_forward(wf, E.bar(1, 0.), weeks=WK)[0])   # bets count from the 3rd on, and the record is empty until then
wf["known"] = float(W + 2 * H); assert list(E.walk_forward(wf, lambda s: ["a"], weeks=WK)[0].ts) == [W + 2 * H]
E.POOL_N = 1   # the tiny tables below test other things
e = E.load(path="/tmp/bt_test.csv.gz")
assert len(e) == 6                                                      # gate dropped two rows
p = e[(e.settled < W)]; s = E.trailing_stats(p)
assert s.loc["a", "n"] == 1 and s.loc["a", "ret"] > 0                   # the unsettled loss is not visible yet
parts = E.walk_forward(e, E.bar(1, 0.0), weeks=WK)
assert set(parts[0].trader) == {"a"} and len(parts[0]) == 2             # b's past return < 0
parts = E.walk_forward(e, E.bar(1, 0.0), E.min_minutes_before(15), weeks=WK)
assert len(parts[0]) == 1                                               # the 6-min bet is skipped
keep = E.last_k_pause(1, 0.0)(e[e.trader == "a"], e)
assert list(keep) == [True, True, True, False]                          # after the settled loss, a is paused
# postponed game: 5 bets a day before the original date, listed start moved 60 days later; plus a normal early bet
D = 86400
pp = pd.DataFrame({"event": [1] * 7 + [2], "ts": [W + i * H for i in range(5)] + [W + 60 * D - H, W + 60 * D - 2 * H, W],
                   "hours_before": [(W + 61 * D - (W + i * H)) / H for i in range(5)] + [1, 2, 120]})
assert sorted(E.drop_postponed(pp).ts) == sorted(pp.ts[5:])             # only the 5 postponed bets are dropped
# entry price: before the switch the 60s ask replaces the 30s one and the closing price stays put; after it nothing changes
q = pd.DataFrame(dict(ts=[E.SWITCH - 10, E.SWITCH + 10], us_ask30=[.50, .50], us_ask60=[.52, .52], us_opp30=[.51, .51], clv_c=[3., 3.]))
x = E.first_quote_after(q).round(6)
assert list(x.us_ask30) == [.52, .50] and list(x.us_opp30) == [.49, .51] and list(x.clv_c) == [1., 3.]
# pick_traders: bets on one game flip together, and stake averages never see the bet itself
from backtest import pick_traders as P
z = P.flip_z(pd.Series([.5, .5, .5, .5]), pd.Series(["a", "a", "b", "b"]), pd.Series([1, 1, 1, 2]))
assert abs(z["a"] - 1) < 1e-9 and abs(z["b"] - 2 ** .5) < 1e-9
sz = pd.DataFrame({"trader": "a", "ts": [W + i * H for i in range(21)], "price": .5, "usd": [10.0] * 20 + [500.0]})
sz.to_csv("/tmp/bt_sizes.csv.gz", index=False); P.SIZES = "/tmp/bt_sizes.csv.gz"
got = P.with_sizes(pd.DataFrame({"trader": "a", "ts": [W + 20 * H, W + 5 * H], "price": .5}))
assert got.usd[0] == 500 and got.med[0] == got.avg[0] == 10 and got.usd.isna()[1]   # under 20 earlier bets: unknown
print("ok")
# team codes and dates that differ on Polymarket US (Dec 22 audit: the scouts and this data missed a third of NBA games)
from polytrader import us_prices as U
from shared import api
assert api.us_slugs("nba-gsw-mil-2026-12-20") == ["nba-gsw-mil-2026-12-20", "nba-gs-mil-2026-12-20"]
assert "nfl-lar-sf-2026-12-13" in api.us_slugs("nfl-la-sf-2026-12-14") and api.us_slugs("cbb-a-b-2026-12-20") == ["cbb-a-b-2026-12-20"]
assert "nba-gsw-mil-2026-12-20" in api.intl_slugs("nba-gs-mil-2026-12-20") and "nfl-la-sf-2026-12-14" in api.intl_slugs("nfl-lar-sf-2026-12-13")
mk = lambda s, names: {"slug": s, "sides": [{"description": n, "long": i == 0, "team": []} for i, n in enumerate(names)]}
U.S.get = lambda url, p: {"events": [{"slug": p["slug"], "markets": [
    {"slug": m["slug"], "marketSides": m["sides"]} for m in (mk("aec-nba-gs-mil-2026-12-20", ("Warriors", "Bucks")),
                                                             mk("tsc-nba-gs-mil-2026-12-20-227pt5", ("Over", "Under")))]}]} \
    if p["slug"] == "nba-gs-mil-2026-12-20" else {"events": []}
bet = lambda rest, outs, o: U.match({"event_slug": "nba-gsw-mil-2026-12-20", "token_id": o},
                                    {"slug": "nba-gsw-mil-2026-12-20" + rest, "outcomes": outs, "clob_token_ids": '["0", "1"]'})
assert bet("", '["Warriors", "Bucks"]', "1") == ("aec-nba-gs-mil-2026-12-20", "short")
assert bet("-total-227pt5", '["Over", "Under"]', "1") == ("tsc-nba-gs-mil-2026-12-20-227pt5", "short")
# live bot: a night NFL game listed a day earlier on the US site is found; other leagues never borrow the day before
from shared import us
us.api.us_event = lambda s: s if s in ("nfl-det-min-2026-12-20", "nba-gs-mil-2026-12-19") else None
us._US_INDEX = {"nfl": {"2026-12-20": ["nfl-kc-cin-2026-12-20", "nfl-det-min-2026-12-20"]}, "nba": {"2026-12-19": ["nba-gs-mil-2026-12-19"]}}
assert us.us_event_for("nfl-det-min-2026-12-21") == "nfl-det-min-2026-12-20"
assert us.us_event_for("nba-gsw-mil-2026-12-20") is None and us.us_event_for("nfl-min-det-2026-12-21") is None
print("ok, live NFL dates")
# a 400 is final: no retries, no waiting; a 503 is still retried
hits, naps, _S, _sleep = [], [], api._S, api.time.sleep
def reply(code):
    r = api.requests.Response(); r.status_code, r._content = code, b"{}"
    return type("S", (), {"get": lambda s, *a, **k: hits.append(code) or r})()
api.time.sleep = naps.append
for code in (400, 503):
    api._S = reply(code)
    try: api.get("http://x", tries=3); raise AssertionError("should raise")
    except (api.requests.HTTPError, RuntimeError): pass
api._S, api.time.sleep = _S, _sleep
assert hits == [400, 503, 503, 503] and len(naps) == 3, (hits, naps)
# trader + sport pair books: right picks, only the picked sport, never an empty-book price, no duplicates; only pairs_usgate is real money
from polytrader import config as C, run, scout as SC
P5 = SC.pick_pairs({("0xa", "cbb"): [.2] * 100, ("0xb", "nba"): [.3] * 60, ("0xc", "nba"): [.9] * 49, ("0xd", "nfl"): [.06] * 200}, {"0xa": "A"})
pk = lambda k, p=P5: [(x["wallet"], x["sport"]) for x in p[k]]
assert pk("pairs") == [("0xb", "nba"), ("0xa", "cbb"), ("0xd", "nfl")] and pk("sports") == [("0xb", "nba"), ("0xa", "cbb")] and pk("both") == pk("pairs")
P9 = SC.pick_pairs({(f"0x{i}", s): [.5 + i / 100] * 60 for i in range(9) for s in ("nba", "nhl")}, {})
assert len(P9["pairs"]) == 5 and len(P9["sports"]) == 10 == len(P9["both"]) and not {"0x0", "0x3"} & {w for w, _ in pk("sports", P9)}
cold = SC.pick_pairs({("0xc", "cbb"): [.5] * 70 + [-.1] * 50, ("0xd", "nba"): [-.1] * 50 + [.5] * 70}, {})["pairs"]
assert {x["wallet"]: x["last50"] for x in cold} == {"0xc": -.1, "0xd": .5}   # the latest 50 only
new = ("pairs_usgate", "sports_usgate", "both_usgate", "close_usgate")
# closing-price picks: 50+ copies, average gain above the average fee, most gain first; a copy without a close still counts as a copy
G5 = SC.pick_close({("0xa", "nba"): [(2.0, 1.6)] * 60, ("0xb", "nba"): [(3.0, 1.6)] * 49, ("0xc", "nfl"): [(1.5, 1.6)] * 90, ("0xd", "cbb"): [(4.0, 1.6)] * 30 + [(None, 1.6)] * 20, ("0xe", "nhl"): [(None, 1.6)] * 80}, {"0xa": "A"})
assert [(x["wallet"], x["clv_c"]) for x in G5] == [("0xd", 4.0), ("0xa", 2.0)]
assert list(C.LIVE_BOOKS) == ["pairs_usgate"] and set(C.BOOKS) == {"slices_usgate", "gap_usgate", *new} and all(C.BOOKS[n]["source"] in C.SLICE_SOURCES for n in new)
b = C.BOOKS["pairs_usgate"]
assert all(b[k] for k in ("us_price_gate", "taker_only", "pregame_only", "skip_if_other_side", "one_per_game")) and b["min_minutes_before"] == 15
wait = {k: {"tr": {"timestamp": run.now_ts() - m * 60}} for k, m in (("new", 5), ("stuck", C.MAX_TRADE_AGE_MIN + 1))}
assert list(run.fresh(wait)) == ["new"]   # a trade that keeps erroring is dropped once it is too old to copy
bought, held = [], {"cash": 1e4, "fees": 0.0, "positions": {}, "pending": {}}
run.load = lambda p, d=None: {"slices": [{"wallet": "0xa", "name": "A", "sport": "cbb"}]} if p.endswith("scout_pairs.json") else d
run.market_info = lambda c, s=None: {"category": "Sports", "fee_rate": .0695, "game_start": "2030-01-01T00:00:00Z", "end_date": "", "slug": ""}
run.us_match = lambda *a: (True, "m", "0.50"); run._us_pick.update({(s, s, "X"): ("us", True) for s in ("cbb-a-b-2030-01-01", "nba-a-b-2030-01-01")})
run.api.is_taker_fill, run.api.holds_other_side, run.log_fill = (lambda *a: True), (lambda *a: False), (lambda *a: None)
run.bench.record, run.pauses.record, run.live_orders.buy = (lambda *a: None), (lambda *a: None), (lambda *a, **k: bought.append((a[2]["event_slug"], a[4], k)))
run._PF = {"books": {"pairs_usgate": held}}
for i, (ev, px) in enumerate((("nba-a-b-2030-01-01", .5), ("cbb-a-b-2030-01-01", .49), ("cbb-a-b-2030-01-01", .6), ("cbb-a-b-2030-01-01", .5), ("cbb-a-b-2030-01-01", .5))):
    run.handle(held, "pairs_usgate", b, "0xa", "A", {"side": "BUY", "token_id": str(i), "condition_id": f"c{i}", "price": px, "size": 10,
               "timestamp": run.now_ts(), "title": "A vs. B", "outcome": "X", "event_slug": ev, "slug": ev, "transaction_hash": str(i)})
held_n = [p.get("event_slug") for p in held["positions"].values()]
assert held_n == ["cbb-a-b-2030-01-01"] and [x[0] for x in bought] == held_n and not bought[0][2], (held_n, bought)  # one real order, default stake   # not the NBA bet, not above their price or 5c+ under it, and one bet a game
print("ok, live pairs")
# live scout score: copies at or up to 5c under the trader's price count, a far cheaper (fake) ask never does
U.match, _ask = (lambda e, m: ("x", "long")), {}
U.us_ask = lambda *a: _ask["v"]
def scored(ask): _ask["v"] = ask; return U.real_copy_us({"price": 0.42, "timestamp": 0, "payout": 1.0}, {})[0]
assert [scored(a) for a in (0.43, 0.42, 0.37, 0.36)] == [False, True, True, False]
U.us_ask = lambda s, side, t: .40 if t == 30 else {"long": .46, "short": .56}[side] if t == 880 else None   # bought at 30s, start at 1000
_ts, SC.ts_of = SC.ts_of, int
g5 = U.close_gain({"timestamp": 0}, {"game_start": 1000}); assert U.close_gain({"timestamp": 99, "price": .5}, {"game_start": 1000})[0] is None; SC.ts_of = _ts
assert g5[0] == 5.0 and abs(g5[1] - 6.95 * .24) < 1e-9, g5   # closing mid 45c on a 40c ask
print("ok, scout fake asks")
# event discovery keeps going past a page that comes back one short
_get, SC.get = SC.get, lambda u, q: {"events": [{"slug": f"e{q['offset'] + i}"} for i in range(99 if q["offset"] == 0 else 100 if q["offset"] < 8000 else 0)]}
assert len(SC.us_events(0, 1)) == 7999; SC.get = _get
print("ok, event discovery")

# pull_history --leans: specialists per sport and bet type, using only each week's past
sys.argv = ["x", "--since", "2025-11-01", "--until", "2026-03-01", "--leans", "--work", "/tmp/bt_test"]
from backtest import pull_history as H
assert H.clv(.40, .45, .57) == 4.0 and H.clv(.40, .45, .62) is None and H.clv(.40, None, .5) is None   # closing mid minus our ask; 6c+ books left out
nights = [f"nba-a-b-2025-12-{d:02d}" for d in range(1, 13)]
pre = {"under_fan": {(s, "total") for s in nights}, "casual": {(s, "total") for s in nights[:5]}, "ml_fan": {(s, "ml") for s in nights[:9]}}
assert H.lean_pool(pre) == {"under_fan", "ml_fan"}            # 8+ in one bet type
assert H.lean_pool(pre, top=0) == set()
bets = lambda w, k, sector: [{"wallet": w, "event_slug": "nba-a-b", "timestamp": i * 86400, "sector": sector} for i in range(k)]
some = bets("w1", 30, "nba under") + bets("w2", 29, "nba under") + bets("w3", 50, "nba ml dog")
assert {e["wallet"] for e in H.pickable(some)} == {"w3"}
assert {e["wallet"] for e in H.pickable(some, lean_n=30)} == {"w1", "w3"}
# --add: only missing bets, for newly picked pairs and pairs already saved; a saved game keeps its number, a new one gets the next
E_ = lambda w, t, ev: {"wallet": w, "timestamp": t, "price": .5, "event_slug": ev, "smt": "ml"}
old = pd.DataFrame({"trader": ["a", "a"], "ts": [1, 2], "price": .5, "title": "nba ml", "event": [7, 9]})
keep = [E_("a", 1, "nba-x"), E_("a", 5, "nba-x"), E_("a", 6, "nba-y"), E_("b", 5, "nba-z"), E_("c", 5, "nba-x"), E_("a", 2, "nba-p"), E_("a", 2, "nba-q")]
new, ids = H.split_new(keep, [keep[4]], old)
assert [(e["wallet"], e["timestamp"]) for e in new] == [("a", 5), ("a", 6), ("c", 5)] and ids == {"nba-x": 7}   # p and q share a key: no number
assert H.number_events(["nba-x", "nba-y", "nba-x", "nba-y"], ids, 10) == [7, 10, 7, 10]

# leans: score uses the trader's own sport record as the prior in "blend", and small samples are left out
from backtest import leans as L
h = pd.DataFrame({"trader": "a", "sport": "nba", "lean": ["nba under"] * 30 + ["nba over"] * 20, "roi": [.5] * 30 + [0.] * 20})
g = L.score(h, "lean")
assert list(g.sector) == ["nba under"] and abs(g.score.iloc[0] - 15 / 130) < 1e-9
prior = h.groupby(["trader", "sport"]).roi.agg(lambda r: .2)
assert abs(L.score(h, "lean", prior=prior).score.iloc[0] - 35 / 130) < 1e-9
print("lean pool and lean scores ok")

# retest: one bet a game keeps the first bet, stakes weight the ROI, and a pause only counts copies settled before the bet
import numpy as np
from backtest import retest as T
b = pd.DataFrame({"ts": [2, 1, 3], "event": [1, 1, 2], "payout": [1., 0., 1.], "need": .5, "roi": [1., -1., 1.], "fair": [.1, .1, .1], "week": [0, 0, 1], "stake": [1., 1., 3.]})
assert T.score(b, 2, once=True)["bets"] == 2 and abs(T.score(b, 2, once=True)["roi"] - 50) < 1e-9   # -1 at 1x, +1 at 3x
e = pd.DataFrame({"trader": "a", "ts": [0, 1, 2, 10, 30], "settled": [5, 6, 20, 25, 40], "roi": [1., 1., -9., 1., 1.], "hours_before": 1., "sector": "x", "known": 0})
w = T.Week(e, e.iloc[:0], 10)
assert list(T.last_k(w, np.ones(len(w.b), bool), "roi", 2, 0.)) == [True, False]   # the -9 settled at 20: unknown at 10, known at 30
assert not T.ok(dict(bets=299, lo=1, won=60, needed=50)) and not T.ok(dict(bets=300, lo=-.1, won=60, needed=50))
# pull_history --sides: prices land on their own row; a key that fits two bets stays empty
old = pd.DataFrame({"trader": ["0xaaaaaaaa"] * 3, "ts": [1, 2, 2], "price": [.5, .4, .4], "title": ["nba ml"] * 3})
bet = {"wallet": "0xaaaaaaaabb", "timestamp": 1, "price": .5, "event_slug": "nba-a-b", "smt": "ml", "us_slug": "m", "us_side": "long"}
got = H.fill_sides(old, [bet, {**bet, "timestamp": 2, "price": .4}], {"m|long|1": [.52, .49, .5], "m|long|2": [.6, .6, .6]})
assert got.us_opp30[0] == .52 and got.us_before[0] == .49 and got.us_opp30[1:].isna().all() and len(got) == 3
print("retest scoring ok")

# resting orders: only trades inside the window at our price or better count; a trade below our price is a sure fill
import numpy as np
from backtest import resting_orders as RO
t, p, q = np.array([5., 40, 50, 60, 99]), np.array([.4, .5, .5, .49, .1]), np.array([9999., 600, 600, 1, 1])
assert RO.fill_times(t, p, q, .5, 10, 90) == (30, 40, 50) and np.isnan(RO.fill_times(t, p, q, .45, 10, 90)).all()
b = pd.DataFrame({"us_ask30": [.52, .505], "us_opp30": [.50, .5], "price": [.51, .6]})
o = RO.orders(b)
assert np.allclose(o["bid"], .5) and np.allclose(o["bid_1c"], [.51, .5]) and np.allclose(o["trader"], [.51, .504])
print("resting orders ok")
