"""Places ONE of Josh's own bets, started from the dashboard's bet page (bet.html) through .github/workflows/place-bet.yml.

Not part of the bot: it ignores the bot's switch, STOP file and caps, and writes nothing. No dollar cap (Josh, Dec 29).
Its own guards: a request older than 3 minutes is refused (a delayed run can't buy at an old price), a re-run never sends again,
and nothing is retried. The result is printed as a GitHub notice, which the bet page reads."""
import math, os, re, sys, time, uuid
from datetime import datetime, timezone
import requests
from . import live_orders as L

MAX_AGE_S = 180
UNKNOWN = "Polymarket didn't confirm this order, so it may or may not have gone through. Check the Polymarket app before trying again."


class Bad(Exception):
    """A reason nothing was sent, shown as is."""


def build(m, r, held=0.0, now=None):
    """The order for request r = {action buy|sell, side yes|no, price (our side, 0-1), amount ($ to buy, contracts to sell, '' = all), rest}.
    held = contracts of this side free to sell."""
    buy, long, rest = r["action"] == "buy", r["side"] == "yes", r["rest"]
    tick, step, slug = float(m["orderPriceMinTickSize"]), float(m["minimumTradeQty"]), m["slug"]
    if not (math.isfinite(r["price"]) and 0.01 <= r["price"] <= 0.99):
        raise Bad("The price must be between 1 and 99 cents.")
    if r["amount"] is not None and not (math.isfinite(r["amount"]) and r["amount"] > 0):
        raise Bad("The amount must be above 0.")
    whole = lambda x: round(math.floor(x / step + 1e-9) * step, 4)
    if buy:
        if r["amount"] is None:
            raise Bad("No amount given.")
        b = L.build_buy(slug, long, r["price"], tick, step, r["amount"])
        if not b:
            raise Bad("That amount is below the smallest order.")
        order, qty, pay, _ = b
        qty = whole(r["amount"] / pay) if rest else whole(qty)   # a resting order pays no taker fee
    else:
        qty = whole(held if r["amount"] is None else r["amount"])
        if held <= 0 or qty > held + 1e-6:
            raise Bad(f"You have {max(held, 0):g} contracts of this side free to sell.")
        order = L.build_sell(slug, long, r["price"], tick, qty)
    if qty <= 0:
        raise Bad("That's below the smallest order.")
    order.update(quantity=qty, manualOrderIndicator="MANUAL_ORDER_INDICATOR_MANUAL")
    if rest:   # post-only: rejected rather than filled as a taker
        order.update(tif="TIME_IN_FORCE_GOOD_TILL_CANCEL", participateDontInitiate=True)
        gs = m.get("gameStartTime")
        if gs and datetime.fromisoformat(gs.replace("Z", "+00:00")) > (now or datetime.now(timezone.utc)):
            order.update(tif="TIME_IN_FORCE_GOOD_TILL_DATE", goodTillTime=gs)
    return order


def account(method, path, body=None, params=None):
    r = L._api(method, path, body, params=params)
    if r.status_code != 200:
        raise Bad(f"Nothing was sent. Polymarket said ({r.status_code}): {r.text[:200]}")
    return r.json() if r.text else {}


def open_orders(slug):
    return [o for o in account("GET", "/v1/orders/open").get("orders") or [] if o.get("marketSlug") == slug]


def free_to_sell(slug, long):
    """Contracts of our side held, less those already in open sell orders (selling twice could open the other side)."""
    p = (account("GET", "/v1/portfolio/positions", params={"market": slug}).get("positions") or {}).get(slug) or {}
    it = "ORDER_INTENT_SELL_LONG" if long else "ORDER_INTENT_SELL_SHORT"
    up = sum(float(o.get("leavesQuantity") or 0) for o in open_orders(slug) if o.get("intent") == it)
    return round(float(p.get("netPositionDecimal") or 0) * (1 if long else -1) - up, 4)


def send(order):
    """Create the order once. Returns the sentence to show."""
    now = order["tif"] == "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL"
    try:
        r = L._api("POST", "/v1/orders", {**order, **({"synchronousExecution": True, "maxBlockTime": "5"} if now else {})},
                   {"Idempotency-Key": str(uuid.uuid4())}, timeout=20)
    except requests.RequestException:
        return UNKNOWN
    if r.status_code >= 500 or r.status_code == 408:
        return UNKNOWN
    if r.status_code != 200:
        return f"Not placed. Polymarket said ({r.status_code}): {r.text[:200]}"
    try:
        d = r.json()
        if not now:
            time.sleep(1)
            if any(o.get("id") == d["id"] for o in open_orders(order["marketSlug"])):
                return f"Resting: {order['quantity']:g} contracts are up at your price."
            return "Sent, but it isn't in your open orders. It either filled or was rejected: check the Polymarket app."
        ex = d.get("executions") or []
        fills = [e for e in ex if float(e.get("lastShares") or 0) > 0]
        qty = sum(float(e["lastShares"]) for e in fills)
        if not qty:   # only a finished order proves nothing was spent: a bare "new" report may still fill
            over = any((e.get("type") or "").endswith(("_CANCELED", "_EXPIRED", "_REJECTED")) for e in ex)
            return "Nothing filled, so no money moved. The price probably changed." if over else UNKNOWN
        px = sum(float(e["lastShares"]) * float(e["lastPx"]["value"]) for e in fills) / qty
        px = px if order["intent"].endswith("LONG") else 1 - px
        fee = sum(float((e.get("commissionNotionalCollected") or {}).get("value") or 0) for e in fills)
        n = lambda x: f"{x:.2f}".rstrip("0").rstrip(".")   # not :g, which turns big sizes into 1e+06
        end = f"Total cost ${qty * px + fee:.2f}. Pays ${qty:.2f} if it wins." if "_BUY_" in order["intent"] else f"You get ${qty * px - fee:.2f}."
        return f"Filled {n(qty)} of {n(order['quantity'])} contracts at {px * 100:.1f}c. Fee ${fee:.2f}. {end}"
    except (Bad, requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return UNKNOWN


def parse(env):
    r = {k: (env.get(f"BET_{k.upper()}") or "").strip() for k in ("action", "market", "side", "price", "amount", "rest", "sent_at")}
    if env.get("GITHUB_RUN_ATTEMPT", "1") != "1":
        raise Bad("This is a re-run, so nothing was sent. Place a new bet from the bet page.")
    if r["action"] not in ("buy", "sell", "cancel") or r["side"] not in ("yes", "no") or not re.fullmatch(r"[A-Za-z0-9._-]+", r["market"]):
        raise Bad("The bet request is incomplete, so nothing was sent.")
    try:
        r["price"] = float(r["price"] or "nan")
        r["amount"] = float(r["amount"]) if r["amount"] else None
        age = time.time() - float(r["sent_at"])
    except ValueError:
        raise Bad("The bet request has a bad number, so nothing was sent.")
    if not -60 <= age <= MAX_AGE_S:
        raise Bad("GitHub took too long to start, so nothing was sent. Try again.")
    r["rest"] = r["rest"] == "true"
    return r


def run(env):
    r = parse(env)
    slug, long = r["market"], r["side"] == "yes"
    if r["action"] == "cancel":
        mine = open_orders(slug)
        done = 0
        for o in mine:   # one refusal doesn't stop the rest
            try:
                done += L._api("POST", f"/v1/order/{o['id']}/cancel", {"marketSlug": slug}).status_code == 200
            except requests.RequestException:
                pass
        return f"Cancel sent for {done} of {len(mine)} open orders in this market." + (" Check the Polymarket app." if done < len(mine) else "")
    m, _ = L.market(slug)
    if m.get("status") != "MARKET_STATUS_OPEN":
        raise Bad("This market isn't open, so nothing was sent.")
    order = build(m, r, 0.0 if r["action"] == "buy" else free_to_sell(slug, long))
    account("POST", "/v1/order/preview", {"request": order})
    return send(order)


def main():
    try:
        text = run(os.environ)
    except Bad as e:
        text = str(e)
    except Exception as e:   # everything after the order goes out is caught in send(), so nothing was bought here
        text = f"Couldn't reach or read Polymarket ({type(e).__name__}). No order was sent."
    # one line, so text from Polymarket can't start another workflow command
    print("::notice title=bet::" + re.sub(r"[\r\n]+", " ", text).replace("%", "%25"))


if __name__ == "__main__":
    main()
