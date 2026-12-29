"""python3 tools/portal.py: a betting page on your own computer that places YOUR orders through the Polymarket US API,
where the taker fee is 0.0695 x p x (1-p) instead of the app's 0.11 (0.10 / 0.09 / 0.0695 at higher volume).

- Runs on 127.0.0.1 only. Keys come from POLYMARKET_KEY_ID / POLYMARKET_SECRET_KEY, or are typed at start and kept in memory.
- Nothing is sent without a review step. A reviewed order can be sent once, within 2 minutes, exactly as shown, and is never retried.
- "Buy now" is a limit immediate-or-cancel order. "Rest" is post-only (no taker fee) and expires at game start.
- Separate from the bot: it ignores the bot's switch, STOP file and caps, and writes nothing to state/."""
import getpass, json, math, os, re, secrets, sys, threading, time, uuid, webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import requests
from polytrader import live_orders as L

PORT, APP_FEE, TICKET_S = 8787, 0.11, 120
TOKEN = secrets.token_urlsafe(24)
TICKETS, LOCK, MARKETS = {}, threading.Lock(), {}


class Bad(Exception):
    """A problem to show the user as is."""


def has_keys():
    return bool(os.environ.get("POLYMARKET_KEY_ID") and os.environ.get("POLYMARKET_SECRET_KEY"))


# ---- names ------------------------------------------------------------------------------------------------------------
def side_label(m, long):
    """What this side wins on. A spread market's title can describe the OTHER side, so spreads use the side's own team."""
    s = next(s for s in m["marketSides"] if bool(s.get("long")) == long)
    d = s.get("description") or ("Yes" if long else "No")
    if re.fullmatch(r"[+-]\d+(\.\d+)?", d):
        team = (s.get("team") or {}).get("name")
        return f"{team} {float(d):+g}" if team else f"{d} (team unknown)"
    return d


def heading(m):
    t = m.get("sportsMarketType") or ""
    if "spread" in t:
        return "Spread, " + re.sub(r"^[a-z]+_(team|game)_|_spread$", "", t).replace("_", " ")
    return m.get("title") or m.get("question") or m["slug"]


def compact(m):
    q = {bool(s.get("long")): (s.get("quote") or {}).get("value") for s in m.get("marketSides") or []}
    return {"slug": m["slug"], "name": heading(m), "type": m.get("sportsMarketType") or "other",
            "sides": [{"long": lg, "label": side_label(m, lg), "px": float(q[lg]) if q[lg] else None} for lg in (True, False) if lg in q]}


# ---- order math (tested in tools/test_portal.py) ----------------------------------------------------------------------
def levels(book, long, buy):
    """[(our side's price, contracts)] we would trade against, best first."""
    rows = book.get("offers" if long == buy else "bids") or []
    out = [(round(float(r["px"]["value"]) if long else 1 - float(r["px"]["value"]), 4), float(r["qty"])) for r in rows]
    return sorted(out, reverse=not buy)


def worst_needed(lv, buy, amount):
    """Price of the last level needed to spend `amount` dollars (buy, fee included) or sell `amount` contracts."""
    left = amount
    for px, q in lv:
        left -= q * (px + L._fee(px)) if buy else q
        if left <= 1e-9:
            return px
    return lv[-1][0] if lv else None


def simulate(lv, buy, limit, qty):
    """(contracts filled, average price, API fee, app fee) for a limit order against the book."""
    got = usd = shape = 0.0
    for px, q in lv:
        if got >= qty - 1e-9 or (px > limit + 1e-9 if buy else px < limit - 1e-9):
            break
        n = min(q, qty - got)
        got, usd, shape = got + n, usd + n * px, shape + n * px * (1 - px)
    return round(got, 4), (usd / got if got else None), L.C.US_TAKER_FEE * shape, APP_FEE * shape


def build(m, book, long, buy, amount, rest, limit=None, now=None):
    """(order, summary) for a review. amount = dollars to spend at most (buy) or contracts (sell); limit = our side's price."""
    if not (isinstance(amount, (int, float)) and math.isfinite(amount) and amount > 0):
        raise Bad("Enter an amount above 0.")
    if limit is not None and not (math.isfinite(limit) and 0.01 <= limit <= 0.99):
        raise Bad("The price must be between 1 and 99 cents.")
    slug, tick, step = m["slug"], float(m["orderPriceMinTickSize"]), float(m["minimumTradeQty"])
    lv, own = levels(book, long, buy), levels(book, long, not buy)
    if limit is None:
        limit = (own[0][0] if own else None) if rest else worst_needed(lv, buy, amount)
        if limit is None:
            raise Bad("Nobody is quoting this side. Set your own price and rest it." if not rest else "No price to match: type one.")
    whole = lambda x: round(math.floor(x / step + 1e-9) * step, 4)
    if buy:
        b = L.build_buy(slug, long, limit, tick, step, amount)
        if not b:
            raise Bad("That amount is below the smallest order, or the price is outside 1 to 99 cents.")
        order, qty, pay, _ = b
        qty = whole(amount / pay) if rest else whole(qty)
    else:
        qty = whole(amount)
        order = L.build_sell(slug, long, limit, tick, qty)
        yes = float(order["price"]["value"])
        pay = yes if long else 1 - yes
    if qty <= 0:
        raise Bad("Below the smallest order size.")
    pay = round(pay, 4)
    order.update(quantity=qty, manualOrderIndicator="MANUAL_ORDER_INDICATOR_MANUAL")
    warn, until = [], None
    if rest:
        if lv and (pay >= lv[0][0] - 1e-9 if buy else pay <= lv[0][0] + 1e-9):
            raise Bad(f"That price would trade right away (best is {lv[0][0] * 100:g}c). Use a {'lower' if buy else 'higher'} price, or choose Now.")
        order.update(tif="TIME_IN_FORCE_GOOD_TILL_CANCEL", participateDontInitiate=True)
        gs = m.get("gameStartTime")
        if gs and datetime.fromisoformat(gs.replace("Z", "+00:00")) > (now or datetime.now(timezone.utc)):
            order.update(tif="TIME_IN_FORCE_GOOD_TILL_DATE", goodTillTime=gs)
            until = gs
        else:
            warn.append("The start time has passed or isn't known, so this order stays up until you cancel it.")
        fq, avg, fee, app = qty, pay, 0.0, 0.0
    else:
        fq, avg, fee, app = simulate(lv, buy, pay, qty)
        if not fq:
            warn.append("Nothing would fill at this price right now.")
        elif fq < qty - 1e-6:
            warn.append(f"Only about {fq:g} of {qty:g} contracts would fill. The rest is cancelled.")
        if fq and abs(pay - lv[0][0]) > 0.03 + 1e-9:
            warn.append(f"Your limit is {abs(pay - lv[0][0]) * 100:.1f}c worse than the best price: the book is thin.")
    gross = fq * avg if fq else 0.0
    return order, {"slug": slug, "market": heading(m), "side": side_label(m, long), "buy": buy, "rest": rest, "qty": qty,
                   "limit": pay, "fill_qty": fq, "avg": avg, "fee": fee, "app_fee": app, "until": until, "warn": warn,
                   "total": gross + fee if buy else gross - fee,
                   # the most it can cost: a fill better than the limit costs less even though its fee can be higher
                   "worst": qty * (pay + (0 if rest else L._fee(pay))) if buy else None}


# ---- Polymarket -------------------------------------------------------------------------------------------------------
def gw(path, **params):
    r = requests.get(f"{L.GW}/v1{path}", params=params, timeout=15)
    if r.status_code != 200:
        raise Bad(f"Polymarket error {r.status_code}: {r.text[:150]}")
    return r.json()


def account(method, path, body=None, params=None):
    if not has_keys():
        raise Bad("No API keys: browsing only.")
    r = L._api(method, path, body, params=params)
    if r.status_code in (401, 403):
        raise Bad(f"Polymarket refused the API key ({r.status_code}). Check the key and this computer's clock.")
    if r.status_code != 200:
        raise Bad(f"Polymarket error {r.status_code}: {r.text[:200]}")
    return r.json() if r.text else {}


def get_market(slug, fresh=False):
    if not re.fullmatch(r"[A-Za-z0-9._-]+", slug or ""):
        raise Bad("Bad market name.")
    if fresh or slug not in MARKETS:
        MARKETS[slug] = gw(f"/market/slug/{slug}")["market"]
    return MARKETS[slug]


def name_of(slug, long):
    try:
        m = get_market(slug)
        return {"market": heading(m), "side": side_label(m, long), "question": m.get("question") or ""}
    except (Bad, requests.RequestException, KeyError, StopIteration, ValueError):
        return {"market": slug, "side": "YES" if long else "NO", "question": ""}


def positions():
    out, cur = {}, None
    while True:
        d = account("GET", "/v1/portfolio/positions", params={"limit": 100, **({"cursor": cur} if cur else {})})
        out.update(d.get("positions") or {})
        cur = d.get("nextCursor")
        if d.get("eof", True) or not cur:
            return {s: p for s, p in out.items() if abs(float(p.get("netPositionDecimal") or 0)) > 1e-9 and not p.get("expired")}


def amt(x):
    return float((x or {}).get("value") or 0)


def account_view():
    bal = account("GET", "/v1/account/balances")["balances"][0]
    pos, orders = positions(), account("GET", "/v1/orders/open").get("orders") or []
    pos = [(s, float(p["netPositionDecimal"]), p) for s, p in pos.items()]
    with ThreadPoolExecutor(8) as ex:
        pn = list(ex.map(lambda x: name_of(x[0], x[1] > 0), pos))
        on = list(ex.map(lambda o: name_of(o["marketSlug"], o["intent"].endswith("LONG")), orders))
    return {"buying_power": float(bal.get("buyingPower") or 0),
            "positions": [{"slug": s, "long": n > 0, "qty": abs(n), "cost": amt(p.get("cost")), **nm} for (s, n, p), nm in zip(pos, pn)],
            "orders": [{"id": o["id"], "slug": o["marketSlug"], "buy": "_BUY_" in o["intent"], "left": o.get("leavesQuantity"),
                        "px": amt(o.get("price")) if o["intent"].endswith("LONG") else 1 - amt(o.get("price")), **nm}
                       for o, nm in zip(orders, on)]}


def quote(b):
    long, buy, rest = b.get("long") is True, b.get("buy") is True, b.get("rest") is True
    try:
        amount, limit = float(b.get("amount") or 0), (float(b["limit"]) if b.get("limit") not in (None, "") else None)
    except (TypeError, ValueError):
        raise Bad("Amount and price must be numbers.")
    m = get_market(b.get("slug"), fresh=True)
    book = gw(f"/markets/{m['slug']}/book")["marketData"]
    if m.get("status") != "MARKET_STATUS_OPEN" or book.get("state") != "MARKET_STATE_OPEN":
        raise Bad("This market isn't open for trading right now.")
    order, s = build(m, book, long, buy, amount, rest, limit)
    s["question"] = m.get("question") or ""
    if has_keys():
        have = float((positions().get(m["slug"]) or {}).get("netPositionDecimal") or 0) * (1 if long else -1)
        if not buy:   # contracts already up for sale don't count: selling them twice could open the other side
            it = "ORDER_INTENT_SELL_LONG" if long else "ORDER_INTENT_SELL_SHORT"
            up = sum(float(o.get("leavesQuantity") or 0) for o in account("GET", "/v1/orders/open").get("orders") or []
                     if o.get("marketSlug") == m["slug"] and o.get("intent") == it)
            if s["qty"] > have - up + 1e-6:
                raise Bad(f"You have {max(have - up, 0):g} contracts of this side free to sell" + (f" ({up:g} are in open sell orders)." if up else "."))
        if buy and have < 0:
            s["warn"].append(f"You (or the bot) hold {-have:g} contracts of the other side. Buying this side closes those first.")
        account("POST", "/v1/order/preview", {"request": order})
        s["ticket"] = secrets.token_urlsafe(12)
        with LOCK:
            for k in [k for k, v in TICKETS.items() if v[0] < time.time()]:
                del TICKETS[k]
            TICKETS[s["ticket"]] = (time.time() + TICKET_S, order)
    return s


UNKNOWN = "Polymarket didn't confirm this order, so it may or may not have gone through. Check positions and open orders before trying again."


def place(ticket):
    """Send a reviewed order once. The ticket is used up first, so a double click or a retry can't send it twice."""
    with LOCK:
        exp, order = TICKETS.pop(ticket, (0, None))
    if not order or exp < time.time():
        raise Bad("This review expired or was already sent. Review it again.")
    now = order["tif"] == "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL"
    try:
        r = L._api("POST", "/v1/orders", {**order, **({"synchronousExecution": True, "maxBlockTime": "5"} if now else {})},
                   {"Idempotency-Key": str(uuid.uuid4())}, timeout=20)
    except requests.RequestException:
        return {"status": "unknown", "text": UNKNOWN}
    if r.status_code >= 500 or r.status_code == 408:
        return {"status": "unknown", "text": UNKNOWN}
    if r.status_code != 200:
        return {"status": "rejected", "text": f"Not placed. Polymarket said: {r.text[:200]} ({r.status_code})"}
    try:
        d = r.json()
        if not now:
            time.sleep(1)
            up = any(o.get("id") == d["id"] for o in account("GET", "/v1/orders/open").get("orders") or [])
            return {"status": "resting", "text": "Order is up."} if up else \
                {"status": "unknown", "text": "Sent, but it isn't in your open orders. It either filled or was rejected: check positions."}
        ex = [e for e in d.get("executions") or [] if float(e.get("lastShares") or 0) > 0]
        qty = sum(float(e["lastShares"]) for e in ex)
        if not qty:
            # only a finished order proves nothing was spent: a bare "new" report may still fill
            over = any((e.get("type") or "").endswith(("_CANCELED", "_EXPIRED", "_REJECTED")) for e in d.get("executions") or [])
            return {"status": "none", "text": "Nothing filled, so no money was spent. The price probably moved."} if over else \
                {"status": "unknown", "text": UNKNOWN}
        px = sum(float(e["lastShares"]) * float(e["lastPx"]["value"]) for e in ex) / qty
        px = px if order["intent"].endswith("LONG") else 1 - px
        fee = sum(amt(e.get("commissionNotionalCollected")) for e in ex)
        return {"status": "filled", "text": f"Filled {qty:g} of {order['quantity']:g} contracts at {px * 100:.1f}c. Fee ${fee:.2f}."}
    except (Bad, requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return {"status": "unknown", "text": UNKNOWN}


def search(q):
    ev = gw("/search", query=q, limit=30, status="active").get("events") or []
    return [{"slug": e["slug"], "title": e["title"], "start": e.get("startTime")} for e in ev if not e.get("closed")]


def event(slug):
    ev = gw("/events", slug=slug).get("events") or []
    if not ev:
        raise Bad("Event not found.")
    ms = [compact(m) for m in ev[0].get("markets") or [] if m.get("status") == "MARKET_STATUS_OPEN" and len(m.get("marketSides") or []) == 2]
    return {"title": ev[0]["title"], "start": ev[0].get("startTime"), "markets": ms}


def cancel(b):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", b.get("id") or ""):
        raise Bad("Bad order id.")
    account("POST", f"/v1/order/{b['id']}/cancel", {"marketSlug": b.get("slug")})
    return {"text": "Cancel sent."}


# ---- web server -------------------------------------------------------------------------------------------------------
GET = {"/api/search": lambda q: search(q.get("q", "")), "/api/event": lambda q: event(q.get("slug", "")),
       "/api/account": lambda q: account_view()}
POST = {"/api/quote": quote, "/api/place": lambda b: place(b.get("ticket")), "/api/cancel": cancel}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, kind="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(data))), ("Cache-Control", "no-store"),
                     ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self, routes, arg):
        u = urlparse(self.path)
        # only this page may call us: the Host check stops DNS rebinding, the token stops other sites
        if self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            return self.reply(403, {"error": "Wrong address."})
        if u.path == "/" and routes is GET:
            with open(os.path.join(ROOT, "tools", "portal.html"), encoding="utf-8") as f:
                return self.reply(200, f.read().replace("__TOKEN__", TOKEN).replace("__KEYS__", "true" if has_keys() else "false"), "text/html")
        if not secrets.compare_digest((self.headers.get("X-Portal-Token") or "").encode(), TOKEN.encode()):
            return self.reply(403, {"error": "Reload the page."})
        if u.path not in routes:
            return self.reply(404, {"error": "Not found."})
        try:
            self.reply(200, routes[u.path](arg(u)))
        except Bad as e:
            self.reply(400, {"error": str(e)})
        except requests.RequestException as e:
            self.reply(502, {"error": f"Couldn't reach Polymarket ({type(e).__name__})."})
        except Exception as e:   # never leak a traceback, never hang the page
            self.reply(500, {"error": f"Unexpected problem: {type(e).__name__}."})

    def do_GET(self):
        self.handle_api(GET, lambda u: {k: v[0] for k, v in parse_qs(u.query).items()})

    def do_POST(self):
        def body(_):
            try:
                d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 10000)))
            except ValueError:
                raise Bad("Bad request.")
            if not isinstance(d, dict):
                raise Bad("Bad request.")
            return d
        self.handle_api(POST, body)


def main():
    if not has_keys() and sys.stdin.isatty():
        print("API key from https://polymarket.us/developer (kept in memory only). Press Enter to just browse.")
        kid = input("Key ID: ").strip()
        if kid:
            os.environ["POLYMARKET_KEY_ID"], os.environ["POLYMARKET_SECRET_KEY"] = kid, getpass.getpass("Secret key (hidden): ").strip()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Portal: http://127.0.0.1:{PORT}  ({'ready to bet' if has_keys() else 'browsing only, no keys'}). Ctrl+C stops it.")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
