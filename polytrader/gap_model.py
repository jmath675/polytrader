"""The gap_usgate paper book (Dec 27, Josh: "build it paper only"). Never real money: it is not in config.LIVE_BOOKS.

Follow a skilled trader's moneyline bet when US prices haven't caught up. The move we expect = skill, how far the US price sits under
the trader's own, the book's width and the last minute's move. Buy only if that beats the ask and fee BOTH at the price 30s after
the trader AND now: judging the late price alone buys the ones that got cheaper for a reason (ideas.csv gap_bot_rule).
Stake = half Kelly with the caps below, held to settlement. Weights and traders come from state/gap_model.json, rewritten every
Tuesday by backtest/blank_page.py."""
import datetime as dt
import json
import os

from shared import api
from . import config as C, live_orders

PATH = os.path.join(C.STATE, "gap_model.json")
KELLY, MAX_GAME, MAX_DAY, DRAWDOWN = 0.5, 0.03, 0.15, 0.20   # half Kelly; 3% of bankroll a game, 15% a day; half stakes after a 20% drop
WAIT_S = 35   # the first check needs the price 30s after the trader
fee = lambda p: C.US_TAKER_FEE * p * (1 - p)
_model = None


def model():
    global _model
    if _model is None:
        try:
            with open(PATH) as f:
                _model = json.load(f)
        except (OSError, ValueError):
            _model = {"beta": {}, "skills": {}}   # no model, no bets
    return _model


def wallets():
    return {w: w[:10] for w in model()["skills"]}


def sport_of(tr):
    return str(tr.get("event_slug") or "").split("-")[0]


def wants(wallet, tr):
    """A full-game moneyline in a sport where this trader has a record."""
    return bool(tr.get("slug")) and tr["slug"] == tr.get("event_slug") and sport_of(tr) in model()["skills"].get(wallet, {})


def past_asks(us_slug, long, ts):
    """Both sides' asks (ours, theirs) at 60s before and 30s after ts, from the US minute history. None where there is no quote."""
    d = api.get(f"{api.US}/price-history", {"symbol": us_slug, "timestamp.startTimestamp": int(ts) - 1200,
                                            "timestamp.endTimestamp": int(ts) + 60, "fidelity": 1})
    h = sorted(d.get("history") or [], key=lambda p: p["timestamp"])
    def at(t):
        p = next((p for p in reversed(h) if p["timestamp"] <= t), {})
        q = [float(p.get(k) or 0) for k in (("longPrice", "shortPrice") if long else ("shortPrice", "longPrice"))]
        return q if min(q) > 0.01 and max(q) < 0.99 else None
    return at(ts - 60), at(ts + 30)


def ask_now(us_slug, long):
    """Our side's best ask on the live book, or None."""
    m, bbo = live_orders.market(us_slug)
    q = (bbo.get("bestAsk" if long else "bestBid") or {}).get("value")
    if m.get("status") != "MARKET_STATUS_OPEN" or not q:
        return None
    return float(q) if long else 1 - float(q)


def edge(skill, price, before, then, now):
    """(expected profit per contract at the price we can get now, why not). Inputs as in backtest/blank_page.py."""
    ask, other = then
    mid, width = (ask + 1 - other) / 2, ask + other - 1
    if not -1e-9 <= width <= .05 + 1e-9 or abs(mid - price) > .05 + 1e-9 or abs(now - ask) > .05 + 1e-9:
        return None, "book too wide or too far from the trader's price"
    x = {"base": 1, "skill": skill, "pre": ask - before[0], "gap": price - mid, "spr": width}
    pred = sum(b * x[k] for k, b in model()["beta"].items())
    first, late = (pred - (p - mid) - fee(p) for p in (ask, now))
    if min(first, late) <= 0:
        return None, f"not worth it: {first * 100:+.1f}c at 30s, {late * 100:+.1f}c now"
    return late, ""


def stake(bk, ev, ask, now=None):
    """Dollars to bet: half Kelly on the bankroll (open bets at cost) inside the caps. Reads and updates the book's peak."""
    bank = bk["cash"] + sum(p["cost"] + p["fee"] for p in bk["positions"].values())
    bk["peak"] = max(bk.get("peak", 0), bank)
    day = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")
    if bk.get("day", [""])[0] != day:
        bk["day"] = [day, 0.0]
    s = min(KELLY * ev / (1 - ask - fee(ask)), MAX_GAME) * bank
    if bank < (1 - DRAWDOWN) * bk["peak"]:
        s /= 2
    return max(0.0, min(s, MAX_DAY * bank - bk["day"][1], bk["cash"]))


def check(bk, wallet, tr, pick):
    """(US ask, dollars, note) for a trade that passed the book's other rules; ask is None when we skip it."""
    if not pick:
        return None, 0, "no US market side for this outcome"
    before, then = past_asks(*pick, tr["timestamp"])
    now = ask_now(*pick)
    if not (before and then and now):
        return None, 0, "no US quote"
    ev, why = edge(model()["skills"][wallet][sport_of(tr)], tr["price"], before, then, now)
    if ev is None:
        return None, 0, why
    usd = stake(bk, ev, now)
    return now, usd, f"edge {ev * 100:.1f}c, stake ${usd:.2f}"
