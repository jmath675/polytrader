"""Checks for models/cbb/stats_spread.py on made-up data: no look-ahead, sides and lines, Polymarket US prices, limit orders, settling. No network."""
import os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1")
import numpy as np, pandas as pd
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "models/cbb")
import stats_spread as T

# past results against the line: only games two or more days earlier, home and away signs, 5 average games mixed in
G = pd.DataFrame(dict(game_id=[1, 2, 3], date=pd.to_datetime(["2026-12-01", "2026-12-03", "2026-12-06"]), home_id=[1, 2, 1], away_id=[2, 1, 2], home_score=[80, 70, 90], away_score=[70, 70, 60]))
l = pd.DataFrame(dict(close_spread=[-4., 2., -9.], close_total=[140., 150., 150.]), index=[1, 2, 3])
x = lambda d: pd.DataFrame(dict(home_id=[1], away_id=[2], asof=pd.to_datetime([d])))
r = T.against_line(G, l, x("2026-12-04")).iloc[0]; assert np.isclose(r.home_beat, (6 - 2) / 7) and np.isclose(r.away_beat, (-6 + 2) / 7) and np.isclose(r.home_over, (10 - 10) / 7)
r = T.against_line(G, l, x("2026-12-02")).iloc[0]; assert np.isclose(r.home_beat, 6 / 6) and T.against_line(G, l, x("2026-11-30")).iloc[0].home_beat == 0

# first line seen: side, our side's line, tags, and nothing within 10 hours of tip-off
now = pd.Timestamp("2026-12-30T12:00Z"); zero = {c: 0. for c in T.COLS}
def M(w): return {k: dict(mean=[0.] * len(T.COLS), sd=[1.] * len(T.COLS), w=[w if c == "home_pace" else 0. for c in T.COLS], cuts=[1., 2.]) for k in ("open", "close")}
g = lambda i, pace, sp, h: zero | dict(game_id=i, home_pace=pace, spread=sp, total=140., tip=now + pd.Timedelta(hours=h), home="H", away="A", home_name="Home Hawks", away_name="Away Owls")
d = pd.DataFrame([g(1, 2.5, -3.5, 20), g(2, -1.5, -3.5, 20), g(3, .5, 4., 20), g(4, 9., 1., 9), g(5, 9., np.nan, 20)]); o = T.opens(M(1.), d, now)
assert [(r["event_id"], r["side"], r["line"], r["tags"]) for r in o] == [(1, "home", -3.5, "open20|open10"), (2, "away", 3.5, "open20"), (3, "home", 4., "")]

# Polymarket US: rungs nearest 50c, implied margin, and what $15 costs on each side
usd = lambda v: {"value": str(v)}; cents = lambda v: round(100 * float(v["value"]), 1) if v else None
mk = lambda s, l, b, a: dict(slug=s, line=l, sportsMarketType="basketball_team_full_game_spread", bestBidQuote=usd(b), bestAskQuote=usd(a), closed=False)
q = T.ladder([mk("a", -1.5, .60, .64), mk("b", -3.5, .49, .51), mk("c", -5.5, .40, .42), mk("wide", -4.5, .40, .60), mk("far", 9.5, .9, .92)], cents); assert [r["slug"] for r in q] == ["b", "c", "a"]
assert abs(T.implied(q[:1]) - 3.5) < 1e-9
from real_books import fill
b = dict(offers=[dict(px=usd(.52), qty="1000")], bids=[dict(px=usd(.47), qty="1000")]); assert T.cost(b, True, cents, fill) == round(.52 + .0695 * .52 * .48, 4) and T.cost(b, False, cents, fill) == round(.53 + .0695 * .53 * .47, 4) and T.cost({}, True, cents, fill) is None

# settling: both sides, push, not played, limit order filled or not, no price
R = lambda **k: dict.fromkeys(T.FIELDS) | dict(status="open", tip="2026-12-30T00:00Z", event_id=1, log="open", tags="open10") | k
L = pd.DataFrame([R(side="home", line=-9.5, price=.5238), R(side="away", line=9.5, price=.5238), R(side="home", line=-10., price=.5238), R(event_id=7, side="home", line=1.), R(event_id=8, side="home", line=1., tip="2026-12-20T00:00Z"),
                  R(log="us", tags="us10", side="home", line=-9.5, price=.53, limit=.5, slug="hit"), R(log="us", tags="us10", side="away", line=9.5, price=.53, limit=.5, slug="miss"), R(log="us", tags="us10", side="home", line=-9.5, limit=.5, slug="hit")])
for c in ("win", "pnl", "price", "limit", "limit_filled", "limit_pnl"): L[c] = L[c].astype(float)
Z = T.settle(L, {1: 10}, now, lambda r: r.slug == "hit")
assert Z.status.tolist() == ["settled", "settled", "void", "open", "void", "settled", "settled", "settled"] and Z.win.tolist()[:2] == [1, 0] and np.allclose(Z.pnl[[0, 1, 5, 6]], [.4762, -.5238, .47, -.53])
assert Z.limit_filled.tolist()[5:] == [1, 0, 1] and Z.limit_pnl[5] == .5 and np.isnan(Z.limit_pnl[6]) and np.isnan(Z.pnl[7])
s = T.summary(Z).set_index("test"); assert s.settled.to_dict() == {"open10": 2, "open20": 0, "open10_us": 0, "us10": 2, "us10_limit": 2} and s.no_fill["us10_limit"] == 1 and s.no_fill["us10"] == 1
print("cbb stats spread tests ok")
