"""Were the prices in data/nfl/us_prices really for sale? Saves the real order book 10-14 hours before kickoff for a sample of thin NFL markets
(halves, quarters, team totals, props) -> data/nfl/real_books.csv. On Dec 22, 22 of 24 of them shown 1c wide had a best order of only 0.01 shares,
and buying $15 of each side cost a median $1.18 per $1 pair, not $1.01. Price tests need these books, not the displayed price.
bid / ask / *_qty = best orders in the book (blank = nobody there), cents and shares. long_15 / short_15 = average cents to buy $15 of each side.
Usage: python models/nfl/real_books.py   (hourly in the nfl-real-books workflow)"""
import datetime as dt, os, random, time
import pandas as pd
import us_prices as N
from predict import SCHEDULE

OUT, PER_GAME = "data/nfl/real_books.csv", 40


def cents(v):
    return round(100 * float(v["value"]), 1) if v and v.get("value") else None


def best(orders, pick):
    """(price, shares) at the best level."""
    if not orders: return None, 0.0
    p = pick(cents(o["px"]) for o in orders)
    return p, sum(float(o["qty"]) for o in orders if cents(o["px"]) == p)


def fill(levels, dollars=15):
    """Average cents to spend `dollars` on [(cents, shares)]; None if the book runs out."""
    left, shares = float(dollars), 0.0
    for c, q in sorted(levels):
        n = min(q, 100 * left / c); shares += n; left -= n * c / 100
        if left < 1e-9: return round(100 * dollars / shares, 1)


def thin(m):
    b, a = cents(m.get("bestBidQuote")), cents(m.get("bestAskQuote"))
    return "full_game_spread" not in m["sportsMarketType"] and "team_full_game_total" not in m["sportsMarketType"] and None not in (a, b) and 8 < (a + b) / 2 < 92


if __name__ == "__main__":
    assert best([{"px": {"value": ".4"}, "qty": "5"}, {"px": {"value": ".5"}, "qty": "7"}], max) == (50.0, 7.0) and best([], min) == (None, 0.0)
    assert fill([(50, .01), (60, 1000)]) == 60.0 and fill([(50, 10)]) is None and fill([(60, 12.5), (50, 15)]) == 54.5
    now = dt.datetime.now(dt.UTC); g = pd.read_csv(SCHEDULE) if isinstance(SCHEDULE, str) else SCHEDULE
    done = set(pd.read_csv(OUT).game_id) if os.path.exists(OUT) else set()
    for r in g[g.gameday.between(str(now.date() - dt.timedelta(1)), str(now.date() + dt.timedelta(1)))].itertuples():
        e = None if r.game_id in done else N.event(r)
        ms = [m for m in (e or {}).get("markets", []) if m.get("gameStartTime")]
        if not ms: continue
        h = (dt.datetime.fromisoformat(ms[0]["gameStartTime"].replace("Z", "+00:00")) - now).total_seconds() / 3600
        if not 10 <= h <= 14: continue
        ok = [m for m in ms if thin(m)]
        print(r.game_id, f"{h:.1f}h out,", len(ok), "thin markets with a price, of", len(ms), flush=True)
        rows = []
        for m in random.sample(ok, min(PER_GAME, len(ok))):
            b = N.get(f"markets/{m['slug']}/book").get("marketData") or {}; time.sleep(2)   # the book endpoint allows few calls
            (bid, bq), (ask, aq) = best(b.get("bids"), max), best(b.get("offers"), min)
            rows.append(dict(game_id=r.game_id, at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"), hours=round(h, 1), slug=m["slug"], bid=bid, bid_qty=bq, ask=ask, ask_qty=aq,
                             long_15=fill([(cents(o["px"]), float(o["qty"])) for o in b.get("offers") or []]),
                             short_15=fill([(100 - cents(o["px"]), float(o["qty"])) for o in b.get("bids") or []])))
        if rows: pd.DataFrame(rows).to_csv(OUT, mode="a", header=not os.path.exists(OUT), index=False)
