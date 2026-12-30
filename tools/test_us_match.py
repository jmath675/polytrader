"""Matching a trader's bet to the Polymarket US market and side a real order uses (shared/us.py), and paper fills (run.py, fills.py). No network, no orders."""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from shared import us as U
from polytrader import fills, run

SLUG = "nfl-nyg-det-2026-12-28"; NYG, DET = [{"name": n, "alias": a, "abbreviation": b} for n, a, b in (("New York Giants", "Giants", "nyg"), ("Detroit Lions", "Lions", "det"))]
def mk(slug, typ, a, b, line=None, bid="0.53", ask="0.55"):
    side = lambda x, long: {"description": x[0], "team": x[1], "long": long}
    return {"slug": slug, "question": slug, "sportsMarketType": "football_" + typ, "line": line, "marketSides": [side(a, True), side(b, False)], "bestBidQuote": {"value": bid}, "bestAskQuote": {"value": ask}}
ML = mk(f"aec-{SLUG}-v2", "team_full_game_winner", ("Giants", NYG), ("Lions", DET))
SP = lambda x, typ="full_game_spread", pre="asc": mk(f"{pre}-{SLUG}-neg-{str(x).replace('.', 'pt')}", typ, (f"-{x}", DET), (f"{x}", NYG), -x)
TOT = lambda x, typ="full_game_total": mk(f"tsc-{SLUG}-{str(x).replace('.', 'pt')}", typ, ("Over", None), ("Under", None), x)
def pick(markets, market, outcome, slug=SLUG):
    """(US market, our side is YES, price) for a trader's bet, or None."""
    U._us_cache.clear(); U._us_pick.clear(); U._us_cache[slug] = {"slug": SLUG, "markets": markets}
    _, _, price = U.us_match(slug, market, outcome); p = U._us_pick.get((slug, market, outcome)); return p and (*p, price)

ALL = [SP(3.5, "first_half_spread", "asc-1h"), TOT(24.5, "first_half_total"), SP(6.5), SP(7.5), TOT(47.5), TOT(48.5), ML]
# winner: YES costs the ask, NO costs 1 - bid
assert pick(ALL, SLUG, "Giants") == (ML["slug"], True, "0.55") and pick(ALL, SLUG, "Lions") == (ML["slug"], False, "0.470")
# spreads: both teams, exact line only, and first half never mixes with full game
assert pick(ALL, SLUG + "-spread-home-6pt5", "Lions") == (SP(6.5)["slug"], True, "0.55") and pick(ALL, SLUG + "-spread-home-6pt5", "Giants")[:2] == (SP(6.5)["slug"], False)
assert pick(ALL, SLUG + "-1h-spread-home-3pt5", "Lions")[0] == ALL[0]["slug"]
# totals: exact line and half, Over is YES
assert pick(ALL, SLUG + "-total-47pt5", "Over")[:2] == (TOT(47.5)["slug"], True) and pick(ALL, SLUG + "-total-47pt5", "Under")[:2] == (TOT(47.5)["slug"], False)
assert pick(ALL, SLUG + "-1h-total-24pt5", "Over")[0] == TOT(24.5)["slug"] and pick(ALL, SLUG + "-total-24pt5", "Over") is None and pick(ALL, SLUG + "-total-44pt5", "Over") is None
# never a market for what the US site doesn't list
assert pick(ALL, SLUG + "-team-total-home-24pt5", "Over") is None and pick(ALL, SLUG + "-1q-total-47pt5", "Over") is None
MISSES = {"line not listed": "-spread-home-9pt5", "other team favored": "-spread-away-6pt5", "only the first half has that line": "-spread-home-3pt5", "1h asked, only full game listed": "-1h-spread-home-6pt5",
          "a quarter is not the full game": "-1q-spread-home-6pt5", "nor is a second half": "-2h-spread-home-6pt5", "a half's winner is not its spread": "-1h-moneyline"}
for why, m in MISSES.items():
    got = pick(ALL, SLUG + m, "Lions"); print(f"{why}: {got}") if "-v" in sys.argv else None
    assert got is None, (why, got)

# paper fills: walk the asks up to the limit, price plus fee inside the budget; skip prices that collapsed; sell into the bids
run.api.book = lambda t: ([(.40, 5), (.50, 10), (.51, 100), (.60, 100)], [(.48, 10), (.45, 10), (.30, 10)])
sh, cost, fee = run.fill_buy("t", .45, .52, 10, .07); assert abs(cost + fee - 10) < 1e-9 and sh > 10 and abs(cost - (5 + (sh - 10) * .51)) < 1e-9
assert run.fill_buy("t", .52, .55, 10, .07) == (0, 0, 0)
got, fee, note = run.fill_sell("t", 25, .45, 0); assert abs(got - (4.8 + 4.5 + 5 * .45)) < 1e-9 and "5.0 sh beyond" in note
# the fills log: one file a day, read back in order, header once
fills.DIR = tempfile.mkdtemp(); fills.ARCHIVE = fills.LEGACY = os.path.join(fills.DIR, "none")
for d in ("02", "01", "02"): fills.write({"time_utc": f"2026-12-{d}T00:00:00Z", "usdc": 1, "x": 9}, ["time_utc", "usdc"])
assert [r["time_utc"][8:10] for r in fills.rows()] == ["01", "02", "02"] and len(list(fills.rows("2026-12-02"))) == 2
print("ok, US matching and fills")
