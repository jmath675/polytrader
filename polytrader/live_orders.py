"""Real-money copy orders on Polymarket US (Dec 15, user: "prepare to run this with real money").

Dry run unless the environment has POLYMARKET_LIVE_TRADING=1 (only the user sets it). Every BUY a live book makes
becomes one limit IMMEDIATE_OR_CANCEL order at the trader's price or better; trader sells are mirrored the same way.
Dry runs price the order on the public US order book and record it in the `real_dry` book; live orders go to `real`.

Safety (Polymarket US bot checklist, docs.polymarket.us/.well-known/agent-skills/polymarket-us/skill.md):
- caps in config.REAL are checked before every order; spend is added to state/live/ledger.json before sending;
- state/live/STOP halts every order (the user can add it from the GitHub web UI; the code adds it on an ambiguous
  result, a 401/403, or when the account drops below the floor). Orders are IOC, so nothing rests to cancel;
- every live create is previewed first, carries an Idempotency-Key and is never retried;
- keys are read from POLYMARKET_KEY_ID / POLYMARKET_SECRET_KEY only and never logged."""
import base64, csv, datetime as dt, json, math, os, time, uuid
import requests
from shared import api
from . import config as C

API, GW = "https://api.polymarket.us", "https://gateway.polymarket.us"
DIR = os.path.join(C.STATE, "live")
STOP, ORDERS = os.path.join(DIR, "STOP"), os.path.join(DIR, "orders.csv")
ORDER_FIELDS = ["time_utc", "mode", "book", "trader", "title", "us_slug", "intent", "price_value", "qty", "max_cost",
                "status", "order_id", "filled_qty", "fill_px", "fee", "paper_px", "trader_px", "slip_c", "note"]


def live():
    return os.environ.get("POLYMARKET_LIVE_TRADING") == "1"


def book_name():
    return "real" if live() else "real_dry"


def stopped():
    return os.path.exists(STOP)


def halt(reason):
    os.makedirs(DIR, exist_ok=True)
    with open(STOP, "a") as f:
        f.write(f"{dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC {reason}\n")
    print(f"LIVE ORDERS STOPPED: {reason}")


# ---- pure order math (tested in tools/test_live_orders.py) ----------------------------------------------------------
def _fee(px):
    return C.US_TAKER_FEE * px * (1 - px)


def build_buy(us_slug, long, max_px, tick, min_qty, stake):
    """Limit IOC buy of our side paying at most max_px per contract. price.value is always the YES price.
    Returns (order, qty, pay_px, max_cost) or None when the price is off the 0.01-0.99 range or qty is 0."""
    if long:
        yes = math.floor(max_px / tick + 1e-9) * tick
        pay = yes
    else:  # buying NO at q = selling YES at 1-q; round the YES price up so we pay no more than q
        yes = math.ceil((1 - max_px) / tick - 1e-9) * tick
        pay = 1 - yes
    yes = round(yes, 6)
    if not 0.01 <= yes <= 0.99:
        return None
    qty = math.floor(stake / (pay + _fee(pay)) / min_qty + 1e-9) * min_qty
    if qty <= 0:
        return None
    order = {"marketSlug": us_slug, "intent": "ORDER_INTENT_BUY_LONG" if long else "ORDER_INTENT_BUY_SHORT",
             "type": "ORDER_TYPE_LIMIT", "price": {"value": f"{yes:.4f}", "currency": "USD"}, "quantity": qty,
             "tif": "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL", "manualOrderIndicator": "MANUAL_ORDER_INDICATOR_AUTOMATIC"}
    return order, qty, round(pay, 6), round(qty * (pay + _fee(pay)), 4)


def build_sell(us_slug, long, min_px, tick, qty):
    """Limit IOC sell of qty of our side, getting at least min_px per contract."""
    if long:
        yes = math.ceil(min_px / tick - 1e-9) * tick
    else:  # selling NO at >= q = buying YES back at <= 1-q
        yes = math.floor((1 - min_px) / tick + 1e-9) * tick
    yes = round(min(max(yes, 0.01), 0.99), 6)
    return {"marketSlug": us_slug, "intent": "ORDER_INTENT_SELL_LONG" if long else "ORDER_INTENT_SELL_SHORT",
            "type": "ORDER_TYPE_LIMIT", "price": {"value": f"{yes:.4f}", "currency": "USD"}, "quantity": qty,
            "tif": "TIME_IN_FORCE_IMMEDIATE_OR_CANCEL", "manualOrderIndicator": "MANUAL_ORDER_INDICATOR_AUTOMATIC"}


def fills_at(order, bbo):
    """Our side's expected fill price if the IOC order would cross the current best quote, else None."""
    yes, it = float(order["price"]["value"]), order["intent"]
    ask, bid = ((bbo.get(k) or {}).get("value") for k in ("bestAsk", "bestBid"))
    ask, bid = (float(ask) if ask else None), (float(bid) if bid else None)
    if it == "ORDER_INTENT_BUY_LONG":
        return ask if ask is not None and ask <= yes + 1e-9 else None
    if it == "ORDER_INTENT_BUY_SHORT":
        return 1 - bid if bid is not None and bid >= yes - 1e-9 else None
    if it == "ORDER_INTENT_SELL_LONG":
        return bid if bid is not None and bid >= yes - 1e-9 else None
    return 1 - ask if ask is not None and ask <= yes + 1e-9 else None  # SELL_SHORT


def risk_block(ledger, open_usd, max_cost, bot_pnl, now=None):
    """Reason the next buy must not go out, or None. ledger = the persisted day totals.
    bot_pnl = the real book's realized P&L now: the day-loss stop counts only the bot's own trades, so manual
    trades in the same account can't pause it (Dec 20 user)."""
    R, day = C.REAL, _day(now)
    d = ledger.get("days", {}).get(day, {})
    if max_cost > R["max_order_usd"]:
        return f"order ${max_cost:.2f} above the ${R['max_order_usd']} per-bet cap"
    if d.get("spent", 0) + max_cost > R["max_day_usd"]:
        return f"daily spend cap ${R['max_day_usd']} reached"
    if d.get("orders", 0) >= R["max_orders_day"]:
        return f"{R['max_orders_day']} orders today"
    if open_usd + max_cost > R["max_open_usd"]:
        return f"open bets ${open_usd:.0f} would pass the ${R['max_open_usd']} cap"
    if bot_pnl is not None and d.get("start_bot_pnl") is not None and d["start_bot_pnl"] - bot_pnl >= R["day_loss_stop"]:
        return f"bot down ${d['start_bot_pnl'] - bot_pnl:.0f} today (stop at ${R['day_loss_stop']})"
    return None


# ---- state ------------------------------------------------------------------------------------------------------------
def _day(now=None):
    return dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).strftime("%Y-%m-%d")


def ledger_path():
    return os.path.join(DIR, "ledger.json" if live() else "ledger_dry.json")  # dry runs never use up live caps


def load_ledger():
    if not os.path.exists(ledger_path()):
        return {"days": {}, "last_order_ts": 0}
    with open(ledger_path()) as f:
        return json.load(f)  # unreadable ledger raises: the caller stops rather than trade without caps


def save_ledger(lg):
    os.makedirs(DIR, exist_ok=True)
    tmp = ledger_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(lg, f, indent=1)
    os.replace(tmp, ledger_path())


def log_order(row):
    os.makedirs(DIR, exist_ok=True)
    new = not os.path.exists(ORDERS)
    with open(ORDERS, "a", newline="") as f:
        w = csv.DictWriter(f, ORDER_FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({"time_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "mode": "live" if live() else "dry",
                    "book": book_name(), **row})


# ---- HTTP -------------------------------------------------------------------------------------------------------------
_key = None


def _headers(method, path):
    global _key
    if _key is None:
        from cryptography.hazmat.primitives.asymmetric import ed25519
        _key = ed25519.Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ["POLYMARKET_SECRET_KEY"])[:32])
    ts = str(int(time.time() * 1000))
    sig = base64.b64encode(_key.sign(f"{ts}{method}{path}".encode())).decode()
    return {"X-PM-Access-Key": os.environ["POLYMARKET_KEY_ID"], "X-PM-Timestamp": ts, "X-PM-Signature": sig,
            "Content-Type": "application/json"}


def _api(method, path, body=None, extra=None, timeout=15, params=None):
    # query params go on the URL but are not signed (docs.polymarket.us raw REST signing)
    return requests.request(method, API + path, json=body, params=params,
                            headers={**_headers(method, path), **(extra or {})}, timeout=timeout)


def market(slug):
    m = requests.get(f"{GW}/v1/market/slug/{slug}", timeout=10).json()["market"]
    bbo = requests.get(f"{GW}/v1/markets/{slug}/bbo", timeout=10).json()["marketData"]
    return m, bbo


def equity():
    """(account value, buying power) now in live mode; None in a dry run (no keys)."""
    if not live():
        return None
    b = _api("GET", "/v1/account/balances").json()["balances"][0]
    return float(b["currentBalance"]) + float(b.get("assetNotional") or 0), float(b["buyingPower"])


DEPOSIT_TYPES = {"ACTIVITY_TYPE_ACCOUNT_DEPOSIT": 1, "ACTIVITY_TYPE_ACCOUNT_WITHDRAWAL": -1, "ACTIVITY_TYPE_TRANSFER": 0}


def net_deposits():
    """Money put in minus money taken out (completed deposits, withdrawals, transfers). Transfers keep their sign."""
    tot, cur = 0.0, None
    while True:
        q = {"limit": 100, "types": list(DEPOSIT_TYPES), **({"cursor": cur} if cur else {})}
        d = _api("GET", "/v1/portfolio/activities", params=q).json()
        for a in d.get("activities") or []:
            c, sign = a.get("accountBalanceChange") or {}, DEPOSIT_TYPES.get(a.get("type"))
            if sign is None or c.get("status") != "ACCOUNT_BALANCE_CHANGE_STATUS_COMPLETED":
                continue
            v = float((c.get("amount") or {}).get("value") or 0)
            tot += sign * abs(v) if sign else v
        cur = d.get("nextCursor")
        if d.get("eof", True) or not cur:
            return tot


def bot_open_value(bk):
    """The bot's open real positions at the current bid for our side (public BBO, no keys)."""
    v = 0.0
    for p in bk.get("positions", {}).values():
        try:
            b = requests.get(f"{GW}/v1/markets/{p['us_slug']}/bbo", timeout=10).json()["marketData"]
            q = b.get("bestBid") if p["long"] else b.get("bestAsk")
            px = float(q["value"]) if q else None
            px = (px if p["long"] else 1 - px) if px is not None else None
        except (requests.RequestException, ValueError, KeyError, TypeError):
            px = None
        v += p["shares"] * px if px is not None else p["cost"] + p["fee"]   # unpriced: at cost
    return v


def account_split(bk, repick=None):
    """Real account P&L split into the bot's copies and everything else (manual trades, interest, rebates).
    None in a dry run or if the account can't be read."""
    if not live():
        return None
    try:
        value, dep = equity()[0], net_deposits()
    except (requests.RequestException, ValueError, KeyError, IndexError):
        return None
    total = value - dep
    bot = sum(b["cash"] + bot_open_value(b) - b["start_cash"] for b in (bk, repick) if b)
    return {"value": round(value, 2), "deposits": round(dep, 2), "pnl": round(total, 2),
            "bot_pnl": round(bot, 2), "manual_pnl": round(total - bot, 2)}


def held(slug):
    """Signed contracts held in slug (NO is negative), from the account."""
    r = _api("GET", "/v1/portfolio/positions")
    r.raise_for_status()   # an error must not read as "nothing held"
    p = r.json().get("positions", {}).get(slug)
    return float(p["netPositionDecimal"]) if p else 0.0


def send(order):
    """Preview, then create once. Returns (status, order_id, filled_qty, avg_yes_px, fee, note). Never retries."""
    if not live():
        return "DRY", "", 0, None, 0, "dry run: not sent"
    try:
        pv = _api("POST", "/v1/order/preview", {"request": order})
    except requests.RequestException as e:
        return "SKIP", "", 0, None, 0, f"preview failed: {type(e).__name__}"
    if pv.status_code in (401, 403):
        halt(f"preview {pv.status_code}: check API keys")
        return "SKIP", "", 0, None, 0, f"preview {pv.status_code}"
    if pv.status_code != 200:
        return "SKIP", "", 0, None, 0, f"preview {pv.status_code}: {pv.text[:120]}"
    try:
        r = _api("POST", "/v1/orders", {**order, "synchronousExecution": True, "maxBlockTime": "5"},
                 {"Idempotency-Key": str(uuid.uuid4())})
    except requests.RequestException as e:
        halt(f"order outcome unknown ({type(e).__name__}) on {order['marketSlug']}: check the account before removing STOP")
        return "UNKNOWN", "", 0, None, 0, "timeout/connection error: STOP set"
    if r.status_code in (401, 403) or r.status_code >= 500:
        halt(f"create {r.status_code} on {order['marketSlug']}: check the account before removing STOP")
        return "UNKNOWN", "", 0, None, 0, f"create {r.status_code}: STOP set"
    if r.status_code != 200:
        return "REJECTED", "", 0, None, 0, f"create {r.status_code}: {r.text[:120]}"
    d = r.json()
    oid, ex = d.get("id", ""), [e for e in d.get("executions") or [] if float(e.get("lastShares") or 0) > 0]
    qty = sum(float(e["lastShares"]) for e in ex)
    px = sum(float(e["lastShares"]) * float(e["lastPx"]["value"]) for e in ex) / qty if qty else None
    fee = sum(float((e.get("commissionNotionalCollected") or {}).get("value") or 0) for e in ex)
    return ("FILLED" if qty else "NO_FILL"), oid, qty, px, fee, ""


# ---- hooks called from run.handle --------------------------------------------------------------------------------------
def _others(name, file):
    """Open real bets of the other strategy, which runs in its own process and file. They share one account, so they never bet the
    same game. An unreadable file raises: no order goes out."""
    path = os.path.join(C.STATE, file)
    if not live() or not os.path.exists(path):
        return []
    with open(path) as f:
        return list((json.load(f)["books"].get(name) or {}).get("positions", {}).values())


def _book(pf):
    return pf["books"].setdefault(book_name(), {"cash": C.REAL["bankroll"], "start_cash": C.REAL["bankroll"],
                                                "realized_pnl": 0.0, "fees": 0.0, "positions": {}, "pending": {}})


def buy(pf, pid, base, us_slug, long, paper_px, log_fill, stake=None):
    """Copy one live-book BUY with real money (or a dry run). base = run.handle's fill row base.
    stake defaults to config.REAL["stake"]; run.handle passes the conviction-sized stake."""
    if not C.NEW_REAL_BUYS:
        return
    stake = C.REAL["stake"] if stake is None else stake
    row = {"trader": base["trader"], "title": base["title"][:80], "us_slug": us_slug, "paper_px": paper_px,
           "trader_px": base["trader_price"]}
    if stopped():
        return log_order({**row, "status": "SKIP", "note": "STOP file present"})
    bk = _book(pf)
    if any(p.get("event_slug") == base["event_slug"] for p in [*bk["positions"].values(), *_others("repick_real", "repick_book.json")]):
        return  # one real position per game: never both sides, never the same bet twice
    try:
        lg = load_ledger()
    except (OSError, ValueError) as e:
        halt(f"ledger unreadable: {e}")
        return
    m, bbo = market(us_slug)
    if m.get("status") != "MARKET_STATUS_OPEN":
        return log_order({**row, "status": "SKIP", "note": f"market {m.get('status')}"})
    b = build_buy(us_slug, long, base["trader_price"], float(m["orderPriceMinTickSize"]), float(m["minimumTradeQty"]), stake)
    if not b:
        return log_order({**row, "status": "SKIP", "note": "price out of range or zero size"})
    order, qty, pay, max_cost = b
    row.update(intent=order["intent"], price_value=order["price"]["value"], qty=qty, max_cost=max_cost)
    est = fills_at(order, bbo)
    if est is None:
        return log_order({**row, "status": "SKIP", "note": "US book no longer at or below the trader's price"})
    eq = equity()
    if eq is not None:
        if eq[0] < C.REAL["floor"]:
            halt(f"account ${eq[0]:.0f} below the ${C.REAL['floor']} floor")
            return log_order({**row, "status": "SKIP", "note": "below floor: STOP set"})
        if eq[1] < max_cost:
            return log_order({**row, "status": "SKIP", "note": f"buying power ${eq[1]:.2f}"})
    day = lg.setdefault("days", {}).setdefault(_day(), {"spent": 0.0, "orders": 0})
    day.setdefault("start_equity", eq[0] if eq else None)   # kept for the record; the stop uses start_bot_pnl
    day.setdefault("start_bot_pnl", bk["realized_pnl"])
    open_usd = sum(p["cost"] + p["fee"] for p in [*bk["positions"].values(), *_others("repick_real", "repick_book.json")])
    why = risk_block(lg, open_usd, max_cost, bk["realized_pnl"])
    if why:
        save_ledger(lg)
        return log_order({**row, "status": "SKIP", "note": why})
    wait = lg.get("last_order_ts", 0) + C.REAL["min_gap_s"] - time.time()
    if wait > 0:
        time.sleep(wait)
    day["spent"] += max_cost  # counted before sending and never lowered
    day["orders"] += 1
    lg["last_order_ts"] = time.time()
    save_ledger(lg)
    status, oid, fq, fpx, fee, note = send(order)
    if status == "DRY":  # dry run: assume the whole order fills at the current best quote
        fq, fee = qty, qty * _fee(est)
        fpx = est if long else 1 - est
    our_px = (fpx if long else 1 - fpx) if fpx is not None else None
    log_order({**row, "status": status, "order_id": oid, "filled_qty": fq, "fill_px": our_px, "fee": round(fee, 4),
               "slip_c": round((our_px - paper_px) * 100, 2) if our_px is not None else "", "note": note})
    if fq:
        cost = fq * our_px
        bk["cash"] -= cost + fee
        bk["fees"] += fee
        bk["positions"][pid] = {"wallet": pid.split(":")[0], "trader": base["trader"], "title": base["title"],
                                "outcome": base["outcome"], "category": base.get("category", "sports"),
                                "condition_id": base["condition_id"], "token_id": base["token_id"], "shares": fq,
                                "cost": cost, "fee": fee, "fee_rate": C.US_TAKER_FEE, "opened_utc": base["time_utc"],
                                "trader_price": base["trader_price"], "event_slug": base["event_slug"],
                                "us_slug": us_slug, "long": long, "order_id": oid}
        log_fill({**base, "book": book_name(), "action": "BUY", "our_price": round(our_px, 4), "shares": round(fq, 2),
                  "usdc": round(cost, 2), "fee": round(fee, 4), "us_listed": True, "us_market": us_slug,
                  "us_price": paper_px, "note": f"{status} {oid}".strip()})


def quote(us_slug, long):
    """(market, our side's ask, our side's mid, spread) from the live US book, or None when it has no two-sided price."""
    m, bbo = market(us_slug)
    ask, bid = ((bbo.get(k) or {}).get("value") for k in ("bestAsk", "bestBid"))
    if ask is None or bid is None:
        return None
    ask, bid = float(ask), float(bid)
    return m, (ask if long else 1 - bid), ((ask + bid) / 2 if long else 1 - (ask + bid) / 2), ask - bid


def repick_left(bk):
    """USD the re-pick strategy may still lose, from its own closed bets. 0 = stopped. Once under one stake it stays stopped,
    whatever its open bets do later, until config.REPICK["restart"] is raised; that starts a new count."""
    k = str(C.REPICK["restart"])
    base = bk.setdefault("stop_base", {}).setdefault(k, bk["realized_pnl"])
    left = C.REPICK["stop_usd"] + bk["realized_pnl"] - base - bk.get("unknown", {}).get(k, 0)   # unknown = orders that may have filled: counted as lost
    if left < C.REPICK["stake"] and k not in bk.setdefault("stopped", []):
        bk["stopped"].append(k)
        print(f"RE-PICK STRATEGY STOPPED: down ${base - bk['realized_pnl']:.0f}")
    return 0.0 if k in bk.get("stopped", []) else left


def buy_repick(pf, pid, base, us_slug, long, m, ask, paper_px, log_fill):
    """One $10 bet of the weekly re-pick strategy at the current US ask (limit, immediate-or-cancel), held to the end.
    Real only when both POLYMARKET_LIVE_TRADING=1 and config.REPICK_REAL; otherwise a dry run that sends nothing.
    paper_px = the price the backtest would use (30s after the trader), so slip_c shows what being later costs."""
    real = live() and C.REPICK_REAL
    name = "repick_real" if real else "repick_dry"
    bk = pf["books"].setdefault(name, {"cash": C.REPICK["stop_usd"], "start_cash": C.REPICK["stop_usd"], "realized_pnl": 0.0,
                                       "fees": 0.0, "positions": {}, "pending": {}})
    row = {"mode": "live" if real else "dry", "book": name, "trader": base["trader"], "title": base["title"][:80], "us_slug": us_slug,
           "paper_px": paper_px, "trader_px": base["trader_price"]}
    skip = lambda why: log_order({**row, "status": "SKIP", "note": why})
    if any(p.get("event_slug") == base["event_slug"] for p in [*bk["positions"].values(), *(_others("real", "portfolio.json") if real else [])]):
        return
    if real and stopped():
        return skip("STOP file present")
    left = repick_left(bk)
    if not left:
        return skip(f"strategy stopped: ${C.REPICK['stop_usd']} loss limit")
    if m.get("status") != "MARKET_STATUS_OPEN":
        return skip(f"market {m.get('status')}")
    b = build_buy(us_slug, long, ask, float(m["orderPriceMinTickSize"]), float(m["minimumTradeQty"]), C.REPICK["stake"])
    if not b:
        return skip("price out of range or zero size")
    order, qty, pay, max_cost = b
    row.update(intent=order["intent"], price_value=order["price"]["value"], qty=qty, max_cost=max_cost)
    if sum(p["cost"] + p["fee"] for p in bk["positions"].values()) + max_cost > left:
        return skip("open bets plus this one could lose more than the limit")
    if not real:
        status, oid, fq, fpx, fee, note = "DRY", "", qty, None, qty * _fee(pay), "dry run: not sent"
        our_px = pay
    else:
        try:
            lg = load_ledger()
        except (OSError, ValueError) as e:
            return halt(f"ledger unreadable: {e}")
        value, power = equity()
        if value < C.REAL["floor"]:
            halt(f"account ${value:.0f} below the ${C.REAL['floor']} floor")
            return skip("below floor: STOP set")
        if power < max_cost:
            return skip(f"buying power ${power:.2f}")
        if held(us_slug):   # a bet we lost track of in a crash, or one Josh placed by hand
            return skip("the account already holds this market")
        day = lg.setdefault("days", {}).setdefault(_day(), {"spent": 0.0, "orders": 0})
        all_open = sum(p["cost"] + p["fee"] for p in [*bk["positions"].values(), *_others("real", "portfolio.json")])
        why = risk_block(lg, all_open, max_cost, None)   # shared account caps; the loss limit above is this strategy's own
        if why:
            return skip(why)
        day["spent"] += max_cost  # counted before sending and never lowered
        day["orders"] += 1
        time.sleep(max(0, lg.get("last_order_ts", 0) + C.REAL["min_gap_s"] - time.time()))
        lg["last_order_ts"] = time.time()
        save_ledger(lg)
        status, oid, fq, fpx, fee, note = send(order)
        if status == "UNKNOWN":
            u, k = bk.setdefault("unknown", {}), str(C.REPICK["restart"])
            u[k] = u.get(k, 0) + max_cost
        our_px = (fpx if long else 1 - fpx) if fpx is not None else None
    log_order({**row, "status": status, "order_id": oid, "filled_qty": fq, "fill_px": our_px, "fee": round(fee, 4),
               "slip_c": round((our_px - paper_px) * 100, 2) if our_px is not None and paper_px else "", "note": note})
    if fq:
        cost = fq * our_px
        bk["cash"] -= cost + fee
        bk["fees"] += fee
        bk["positions"][pid] = {"wallet": pid.split(":")[0], "trader": base["trader"], "title": base["title"], "outcome": base["outcome"],
                                "category": base.get("category", "sports"), "condition_id": base["condition_id"], "token_id": base["token_id"],
                                "shares": fq, "cost": cost, "fee": fee, "fee_rate": C.US_TAKER_FEE, "opened_utc": base["time_utc"],
                                "trader_price": base["trader_price"], "event_slug": base["event_slug"], "us_slug": us_slug, "long": long,
                                "order_id": oid}
        log_fill({**base, "book": name, "action": "BUY", "our_price": round(our_px, 4), "shares": round(fq, 2), "usdc": round(cost, 2),
                  "fee": round(fee, 4), "us_listed": True, "us_market": us_slug, "us_price": paper_px, "note": f"{status} {oid}".strip()})


def follow_sells(pf, log_fill, queued=None):
    """Mirror the sells of whoever each open real bet was copied from, even after they leave the live picks (Dec 22).
    Target = the share of their position they have kept since we copied them. Positions data can lag a sale, which only makes
    us sell too little; the next cycle sells the rest. queued = live-feed trades [(wallet, trade)]: then only those wallets."""
    rows = {}
    for pid, p in list((pf["books"].get(book_name()) or {}).get("positions", {}).items()):
        w = p["wallet"]
        if queued is not None and w.lower() not in {q for q, _ in queued}:
            continue
        try:
            if w not in rows:
                since = min(_opened(x) for x in pf["books"][book_name()]["positions"].values() if x["wallet"] == w)
                rows[w] = api.activity_since(w, since - 1)
                have = {t.get("transaction_hash") for t in rows[w]}
                rows[w] += [t for q, t in queued or [] if q == w.lower() and t.get("transaction_hash") not in have]
            mine = [t for t in rows[w] if str(t["token_id"]) == str(p["token_id"]) and t["timestamp"] >= _opened(p)]
            sells = [t for t in mine[next((i for i, t in enumerate(mine) if t["side"] == "BUY"), len(mine)):] if t["side"] == "SELL"]
            if not sells:
                continue
            if any(t["side"] == "BUY" and t["timestamp"] > sells[0]["timestamp"] and time.time() - t["timestamp"] < 300 for t in mine):
                continue   # bought back in the last 5 min: their size may not include it yet, and we would sell too much
            size = api.position_size(w, p["condition_id"], p["token_id"])
            if size < 1 and not p.get("gone"):   # an empty answer looks the same as a full exit: believe it when seen twice
                p["gone"] = True
                continue
            p["gone"] = size < 1
            keep = kept(mine, size)
            if keep is None:
                print(f"sell of {p['title']}: their trades and position disagree, checked again next cycle")
                continue
            frac = 1 - p.setdefault("shares0", p["shares"]) * keep / p["shares"]
            if frac > 1e-6:
                sell(pf, pid, frac, float(sells[-1]["price"]), f"{sells[-1].get('transaction_hash', '')}:{keep:.2f}", log_fill)
        except Exception as e:
            print(f"real sell error on {p['title']}, retried next cycle: {type(e).__name__} {e}")


def _opened(p):
    return dt.datetime.strptime(p["opened_utc"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc).timestamp()


def kept(trades, now_size):
    """Share of their position a trader kept through the sells after their first buy in `trades` (oldest first), given what
    they hold now. Walks back from now, so later buys never count as sells. None when the size can't be right (data still
    catching up, or an empty answer): a small sale must never look like a full exit."""
    first = next((i for i, t in enumerate(trades) if t["side"] == "BUY"), len(trades))
    after, keep = now_size, 1.0
    for t in reversed(trades[first:]):
        n = float(t["size"])
        if t["side"] == "BUY":
            if n > after * 1.02 + 1:   # they bought more than the size leaves room for
                return None
            after = max(0.0, after - n)
        else:
            keep *= after / (after + n) if after >= 1 else 0.0   # under 1 share left counts as all sold
            after += n
    return keep


def sell(pf, pid, frac, trader_px, tx, log_fill):
    """Sell frac of our real copy after the trader sold. Once per tx key; a failed read before the order is tried again."""
    bk = pf["books"].get(book_name()) or {}
    p = (bk.get("positions") or {}).get(pid)
    if not p or tx in p.setdefault("sell_txs", []):
        return
    row = {"trader": p["trader"], "title": p["title"][:80], "us_slug": p["us_slug"], "trader_px": trader_px}
    if stopped():   # not marked as done: it goes out, at the same limit, once STOP is removed
        return
    m, bbo = market(p["us_slug"])
    mq = float(m["minimumTradeQty"])
    qty = p["shares"] if frac >= 0.999 else math.floor(p["shares"] * frac / mq + 1e-9) * mq
    if live():
        try:
            h = held(p["us_slug"])
        except (requests.RequestException, ValueError, KeyError) as e:
            return print(f"sell: position read failed ({type(e).__name__}), retried next cycle")
        h = h if p["long"] else -h
        # never sell more than we hold, never open the other side, never go below the share we mean to keep (a crash after an
        # order but before the portfolio was saved would otherwise sell twice)
        qty = min(qty, math.floor((h - p["shares"] * (1 - frac)) / mq + 1e-9) * mq if frac < 0.999 else h)
    p["sell_txs"].append(tx)   # before the order goes out, so it is never sent twice
    if qty <= 0:
        return log_order({**row, "status": "SKIP", "note": "sell: nothing held"})
    order = build_sell(p["us_slug"], p["long"], trader_px - C.FALLBACK_EXIT_SLIPPAGE, float(m["orderPriceMinTickSize"]), qty)
    row.update(intent=order["intent"], price_value=order["price"]["value"], qty=qty)
    est = fills_at(order, bbo)
    if est is None:
        return log_order({**row, "status": "SKIP", "note": "sell: no bid near the trader's price; holding to settlement"})
    status, oid, fq, fpx, fee, note = send(order)
    if status == "DRY":
        fq, fee, fpx = qty, qty * _fee(est), (est if p["long"] else 1 - est)
    our_px = (fpx if p["long"] else 1 - fpx) if fpx is not None else None
    log_order({**row, "status": status, "order_id": oid, "filled_qty": fq, "fill_px": our_px, "fee": round(fee, 4), "note": note})
    if fq:
        k = fq / p["shares"]
        basis = (p["cost"] + p["fee"]) * k
        pnl = fq * our_px - fee - basis
        bk["cash"] += fq * our_px - fee
        bk["fees"] += fee
        bk["realized_pnl"] += pnl
        p["shares"] -= fq; p["cost"] *= 1 - k; p["fee"] *= 1 - k
        log_fill({"time_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), "book": book_name(),
                  "action": "SELL", "trader": p["trader"], "title": p["title"], "outcome": p["outcome"],
                  "category": p["category"], "our_price": round(our_px, 4), "shares": round(fq, 2),
                  "usdc": round(fq * our_px, 2), "fee": round(fee, 4), "pnl": round(pnl, 2),
                  "condition_id": p["condition_id"], "token_id": p["token_id"], "event_slug": p["event_slug"],
                  "note": f"{status} {oid}: trader sold {frac:.0%}".strip()})
        if p["shares"] < 0.01:
            del bk["positions"][pid]


def report():
    """Real (or dry) fills vs the paper US price: count, fill rate and average slippage in cents."""
    if not os.path.exists(ORDERS):
        return print("no orders yet")
    rows = [r for r in csv.DictReader(open(ORDERS)) if r["intent"].startswith("ORDER_INTENT_BUY")]
    for mode in ("dry", "live"):
        rs = [r for r in rows if r["mode"] == mode]
        sent = [r for r in rs if r["status"] in ("DRY", "FILLED", "NO_FILL", "UNKNOWN", "REJECTED")]
        filled = [r for r in sent if float(r["filled_qty"] or 0) > 0]
        slip = [float(r["slip_c"]) for r in filled if r["slip_c"]]
        print(f"{mode}: {len(rs)} buy signals, {len(sent)} sent, {len(filled)} filled"
              + (f", slippage vs paper {sum(slip) / len(slip):+.2f}c" if slip else ""))


if __name__ == "__main__":
    report()
