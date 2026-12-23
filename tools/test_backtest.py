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
# live scout score: copies at or up to 5c under the trader's price count, a far cheaper (fake) ask never does
U.match, _ask = (lambda e, m: ("x", "long")), {}
U.us_ask = lambda *a: _ask["v"]
def scored(ask): _ask["v"] = ask; return U.real_copy_us({"price": 0.42, "timestamp": 0, "payout": 1.0}, {})[0]
assert [scored(a) for a in (0.43, 0.42, 0.37, 0.035)] == [False, True, True, False]
print("ok, scout fake asks")
