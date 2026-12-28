"""One sandbox cycle (run every ~5 minutes).

1. Read each watched trader's new trades since the last cycle.
2. BUY (first entry, price 15-85c): paper-buy up to the book's stake by walking the live
   order book, never paying more than trader price + 2c; charge the market's taker fee.
3. SELL by a trader we copied: sell the same fraction of our shares into the live bids.
4. Settle positions whose market has resolved (winning shares -> $1, losers -> $0).
5. For each new copy, note whether the event exists on Polymarket US and its price there.
All paper money; nothing is ever sent to an exchange.
"""
import csv
import datetime as dt
import json
import os
import re
import time

from shared import api
from shared.us import _us_cache, _us_pick, us_match
from . import bench, conflict, config as C
from . import pauses, live_orders, sectors, cashout

SECTORS_OFF = set()  # re-read from state/sectors.json each cycle
_PF = None  # the portfolio of the running cycle (the conflict rule looks across all live books)

PORTFOLIO = os.path.join(C.STATE, "portfolio.json")
FILLS = os.path.join(C.STATE, "fills.csv")
MARKETS = os.path.join(C.STATE, "market_cache.json")
FILL_FIELDS = ["time_utc", "book", "action", "trader", "title", "outcome", "category", "trader_price",
               "our_price", "shares", "usdc", "fee", "pnl", "note", "us_listed", "us_market", "us_price",
               "condition_id", "token_id", "event_slug", "market_slug", "tx"]


def now_ts():
    return int(time.time())


def iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")


def load(path, default):
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return default


def save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def log_fill(row):
    from . import fills
    fills.write(row, FILL_FIELDS)


# ---- market metadata cache ---------------------------------------------------
_cache = None


def market_info(condition_id, event_slug):
    global _cache
    if _cache is None:
        _cache = load(MARKETS, {})
    m = _cache.get(condition_id)
    if m is None:
        gm = api.market_by_condition(condition_id) or {}
        tags = api.event_tags(event_slug) if event_slug else []
        order = ["Sports", "Politics", "Elections", "Geopolitics", "Crypto", "Economy", "Finance",
                 "Business", "Tech", "Science", "Weather", "Culture", "Pop Culture", "Mentions"]
        m = {"fee_rate": api.fee_rate(gm),
             "category": next((c for c in order if c in tags), tags[0] if tags else "Unknown"),
             "question": gm.get("question", ""), "end_date": gm.get("endDate") or "",
             "game_start": gm.get("gameStartTime") or ""}
        _cache[condition_id] = m
    if C.US_MODE:  # we will trade on Polymarket US: its API taker fee applies to every market
        return {**m, "fee_rate": C.US_TAKER_FEE}
    return m


# ---- order book fills ------------------------------------------------------
def fill_buy(token_id, low_px, limit_px, budget, rate):
    """Walk asks between low_px and limit_px spending <= budget (price + fee). Returns shares, cost, fee."""
    asks, _ = api.book(token_id)
    shares = cost = fee = 0.0
    for px, size in asks:
        if px > limit_px + 1e-9:
            break
        if px < low_px - 1e-9:
            continue  # price collapsed since their trade: not the same bet any more
        unit = px + rate * px * (1 - px)
        take = min(size, (budget - cost - fee) / unit)
        if take <= 0:
            break
        shares += take
        cost += take * px
        fee += take * rate * px * (1 - px)
    return shares, cost, fee


def fill_sell(token_id, shares, floor_px, rate):
    """Sell into bids down to floor_px; any remainder is assumed sold at floor_px."""
    _, bids = api.book(token_id)
    left, proceeds, fee = shares, 0.0, 0.0
    for px, size in bids:
        if px < floor_px - 1e-9 or left <= 0:
            break
        take = min(size, left)
        proceeds += take * px
        fee += take * rate * px * (1 - px)
        left -= take
    note = ""
    if left > 1e-9:
        px = max(floor_px, 0.0)
        proceeds += left * px
        fee += left * rate * px * (1 - px)
        note = f"{left:.1f} sh beyond book depth assumed at {px:.3f}"
    return proceeds, fee, note


# ---- main cycle ----------------------------------------------------------------
_RULES = None


def trader_rule(wallet):
    """Per-trader rules learned from 120 days of history (state/trader_rules.json, Dec 7)."""
    global _RULES
    if _RULES is None:
        _RULES = {w.lower(): r for w, r in load(os.path.join(C.STATE, "trader_rules.json"), {}).get("traders", {}).items()}
    return _RULES.get(wallet.lower(), {})


def book_wallets(name, cfg):
    if cfg.get("wallets_from_books"):  # union of other books' traders
        out = {}
        for b in cfg["wallets_from_books"]:
            out.update(book_wallets(b, C.BOOKS[b]))
        return {w: n for w, n in out.items() if w.lower() not in C.DROPPED_WALLETS}
    if cfg.get("wallets_from"):
        base = C.BOOKS[cfg["wallets_from"]]
        cfg = {**base, "include_promoted": cfg.get("include_promoted"), "wallets_from": None}
    if cfg.get("source") == "watchlist":
        return load(os.path.join(C.STATE, "watchlist.json"), {}).get("wallets", {})
    if cfg.get("source") == "watchlist_all":
        wl = load(os.path.join(C.STATE, "watchlist.json"), {})
        return wl.get("wallets_all") or wl.get("wallets", {})
    scout = load(os.path.join(C.STATE, "scout.json"), {})
    if cfg.get("source") == "scout":
        return {w: v["name"] for w, v in scout.get("pool", {}).items()}
    if cfg.get("source") == "records":
        return {x["wallet"]: x["name"] for x in good_records(cfg)}
    if cfg.get("source") in C.SLICE_SOURCES:
        return {x["wallet"]: x["name"] for x in load(os.path.join(C.STATE, cfg["source"] + ".json"), {}).get("slices", [])}
    if cfg.get("source") == "scout_us":
        return {w: v["name"] for w, v in load(os.path.join(C.STATE, "scout_us.json"), {}).get("pool", {}).items()}
    if cfg.get("source") == "scout_elections":
        return {w: v["name"] for w, v in load(os.path.join(C.STATE, "scout_elections.json"), {}).get("pool", {}).items()}
    if cfg.get("source") == "scout_clv":
        clv = load(os.path.join(C.STATE, "scout_clv.json"), {})
        out = {w: v["name"] for w, v in clv.get("pool", {}).items()}
        return out
    wallets = dict(cfg.get("wallets", {}))
    if cfg.get("source") == "scout_millionaires":
        wallets.update({w: v["name"] for w, v in load(os.path.join(C.STATE, "scout_millionaires.json"), {}).get("pool", {}).items()})
    if cfg.get("include_promoted"):
        wallets.update({w: v["name"] for w, v in scout.get("promoted", {}).items()})
    return wallets


def good_records(cfg):
    """Bettor + sport pairs above the book's min_record (state/records.json, written weekly by backtest/records.py). None once it is stale."""
    r = load(os.path.join(C.STATE, "records.json"), {})
    if now_ts() - r.get("updated_ts", 0) > C.RECORDS_MAX_AGE_D * 86400:
        return []
    return [x for x in r["slices"] if x["record"] > cfg["min_record"]]


# market slugs the old bets cover: moneyline, a soccer team or draw, and spreads and totals, full game or first half
TESTED = re.compile(r"(1h-)?(moneyline|spread-(home|away)-\d+pt\d+|total-\d+pt\d+)|draw|[a-z]{3}|")


def tested_market(tr):
    ev, slug = tr.get("event_slug") or "?", tr.get("slug") or ""
    return slug.startswith(ev) and bool(TESTED.fullmatch(slug[len(ev):].lstrip("-")))


def real_wallets():
    """Whoever our open real bets were copied from: watched until those bets close, picked or not."""
    bk = load(PORTFOLIO, {"books": {}})["books"].get(live_orders.book_name(), {})
    return {p["wallet"].lower() for p in bk.get("positions", {}).values()}


def fresh(waiting):
    """Drop trades too old to copy. One that always errors (parlays: 400 from /positions) used to be retried forever (Dec 27)."""
    return {k: v for k, v in waiting.items() if now_ts() - v["tr"]["timestamp"] <= C.MAX_TRADE_AGE_MIN * 60}


def drain_queue():
    """Trades the live websocket listener (live.py) queued since the last cycle: [(wallet, trade), ...]."""
    q = os.path.join(C.STATE, "live_queue.jsonl")
    if not os.path.exists(q) or os.path.getsize(q) == 0:
        return []
    tmp = q + ".processing"
    os.replace(q, tmp)
    out = []
    with open(tmp) as f:
        for line in f:
            try:
                d = json.loads(line); out.append((d["wallet"], d["trade"]))
            except (ValueError, KeyError):
                pass
    os.remove(tmp)
    return out


def skip_slices(wallet):
    """Sport/bet-type slices where the scout found this trader losing to the closing line (idea 2)."""
    out = set()
    for f in ("scout.json", "scout_clv.json", "scout_millionaires.json"):
        out.update(load(os.path.join(C.STATE, f), {}).get("pool", {}).get(wallet, {}).get("skip_slices", []))
    return out


def first_time(pf, ckey, tr):
    """False if this book already handled the trade (the live feed and the backup poll both see it)."""
    done = pf.setdefault("done", {})
    k = f"{ckey}:{tr.get('transaction_hash', '')}:{tr['token_id']}:{tr['side']}"
    if k in done: return False
    done[k] = tr["timestamp"]
    return True


def live_trades(pf):
    """0: trades seen on the live feed (about 1s after they happen), handled right away. Also called between a full cycle's slow steps."""
    queued = drain_queue()
    if queued: _us_cache.clear()   # fresh US prices for every batch
    for wallet, tr in queued:
        for bname, cfg in C.BOOKS.items():
            names = {w.lower(): (w, n) for w, n in book_wallets(bname, cfg).items()}
            if wallet not in names: continue
            w, trader = names[wallet]
            ckey = f"{bname}:{w}"
            if ckey not in pf["cursor"] or tr["timestamp"] <= pf["cursor"][ckey] or not first_time(pf, ckey, tr): continue   # only the poll moves the cursor, so it still finds what the feed missed
            try:
                handle(pf["books"][bname], bname, cfg, w, trader, tr)
            except Exception as e:
                print(f"[{bname}] {trader}: live trade error on {tr.get('title')}: {e}")
        print(f"live: {tr.get('side')} {tr.get('title', '')[:40]} handled {now_ts() - tr['timestamp']:.1f}s after the trade")
    return queued


def catch_up(pf):
    """Between a full cycle's slow steps: handle what the live feed has queued since, sells included."""
    q = live_trades(pf)
    if q: live_orders.follow_sells(pf, log_fill, q)


def main(fast=False):
    os.makedirs(C.STATE, exist_ok=True)
    global _PF, SECTORS_OFF
    SECTORS_OFF = sectors.off_set(C.STATE)
    pf = _PF = load(PORTFOLIO, {"books": {}, "cursor": {}, "created_utc": iso(now_ts())})
    for name, cfg in C.BOOKS.items():
        pf["books"].setdefault(name, {"cash": cfg["start_cash"], "start_cash": cfg["start_cash"],
                                      "realized_pnl": 0.0, "fees": 0.0, "positions": {}})
        pf["books"][name].setdefault("pending", {})
    # a dropped book or trader leaves an old cursor behind, which would make us re-read that trader's trades from then every cycle
    current = {f"{b}:{w}" for b, cfg in C.BOOKS.items() for w in book_wallets(b, cfg)}
    pf["cursor"] = {k: v for k, v in pf["cursor"].items() if k in current}
    t0 = now_ts()

    queued = live_trades(pf)
    # 0b: fills waiting for the taker check (taken trades reach /v2/trades a few minutes late)
    waiting = fresh(pf.pop("taker_wait", {}))
    for k, v in waiting.items():
        if v["book"] not in C.BOOKS: continue
        try:
            handle(pf["books"][v["book"]], v["book"], C.BOOKS[v["book"]], v["wallet"], v["trader"], v["tr"])
        except Exception as e:
            print(f"[{v['book']}] {v['trader']}: taker re-check error: {e}")
            pf.setdefault("taker_wait", {})[k] = v
    live_orders.follow_sells(pf, log_fill, queued if fast else None)   # real bets follow their trader's sells
    if fast:
        save(PORTFOLIO, pf)
        if _cache is not None:
            save(MARKETS, _cache)
        bench._save()
        return
    activity = {}  # wallet -> trades since the oldest cursor any book holds for it

    def trades_for(wallet, since):
        if wallet not in activity:
            oldest = min(v for k, v in pf["cursor"].items() if k.endswith(":" + wallet))
            activity[wallet] = api.activity_since(wallet, oldest)
        return [t for t in activity[wallet] if t["timestamp"] > since]

    # the live feed sees trades first; this backup poll is slow, so it runs every 5 minutes
    poll = t0 - pf.get("polled", 0) >= C.POLL_S
    if poll: pf["polled"] = t0
    from concurrent.futures import ThreadPoolExecutor
    watched = {w for bname, cfg in C.BOOKS.items() for w in book_wallets(bname, cfg)
               if poll and f"{bname}:{w}" in pf["cursor"]}

    def prefetch(w):
        try:
            oldest = min(v for k, v in pf["cursor"].items() if k.endswith(":" + w))
            return w, api.activity_since(w, oldest)
        except Exception as e:
            print(f"prefetch {w[:10]}: {e}")
            return w, None
    with ThreadPoolExecutor(8) as ex:
        for w, rows in ex.map(prefetch, watched):
            if rows is not None:
                activity[w] = rows
    catch_up(pf)

    # 1-3: new trades
    for bname, cfg in C.BOOKS.items():
        bk = pf["books"][bname]
        for wallet, trader in book_wallets(bname, cfg).items():
            ckey = f"{bname}:{wallet}"
            if ckey not in pf["cursor"]:
                pf["cursor"][ckey] = t0  # start fresh: don't copy history
                continue
            if not poll: continue
            try:
                trades = trades_for(wallet, pf["cursor"][ckey])
            except Exception as e:
                print(f"[{bname}] {trader}: activity error {e}")
                continue
            for tr in trades:
                pf["cursor"][ckey] = max(pf["cursor"][ckey], tr["timestamp"])
                if not first_time(pf, ckey, tr): continue
                try:
                    handle(bk, bname, cfg, wallet, trader, tr)
                except Exception as e:
                    print(f"[{bname}] {trader}: error on {tr.get('title')}: {e}")

    # 3a: closing prices for logged pre-game bets (bench rule)
    try:
        bench.update_closes()
    except Exception as e:
        print(f"bench update error: {e}")
    try:  # Sharp or Square podcast picks (experts.py): place new picks, track closes, settle
        from . import experts
        experts.sync_book(pf, experts.update())
    except Exception as e:
        print(f"experts update error: {e}")

    catch_up(pf)
    # 3b: resting limit orders (maker books)
    for bname, bk in pf["books"].items():
        for pid, o in list(bk["pending"].items()):
            try:
                check_limit(bk, bname, pid, o)
            except Exception as e:
                print(f"[{bname}] limit check error {o['title']}: {e}")

    try:  # Dec 21: research only, logs what selling a likely loser early would have returned
        cashout.track(pf)
    except Exception as e:
        print(f"cashout track error: {e}")

    catch_up(pf)
    # 4: settlement (one gamma call per 40 markets)
    conds = sorted({p["condition_id"] for bk in pf["books"].values() for p in bk["positions"].values() if p["condition_id"]})
    mk = {}
    for i in range(0, len(conds), 40):
        try:
            for m in api.closed_markets_by_conditions(conds[i:i + 40]):
                mk[m.get("conditionId")] = m
        except Exception as e:
            print(f"settlement lookup error: {e}")
    for bname, bk in pf["books"].items():
        if bname == "experts":
            continue  # podcast picks settle on the US site inside experts.update()
        for pid, p in list(bk["positions"].items()):
            try:
                settle(bk, bname, pid, p, mk.get(p["condition_id"]))
            except Exception as e:
                print(f"[{bname}] settle error {p['title']}: {e}")

    catch_up(pf)
    pf["done"] = {k: t for k, t in pf.get("done", {}).items() if t > pf["cursor"].get(k.rsplit(":", 3)[0], t)}   # the poll won't return older ones
    pf["last_run_utc"] = iso(now_ts())
    save(PORTFOLIO, pf)
    bench._save()
    if _cache is not None:
        save(MARKETS, _cache)
    for bname, bk in pf["books"].items():
        locked = sum(p["cost"] + p["fee"] for p in bk["positions"].values())
        print(f"[{bname}] cash ${bk['cash']:.2f}  open {len(bk['positions'])} (${locked:.2f} tied up)  "
              f"resting orders {len(bk['pending'])}  "
              f"realized ${bk['realized_pnl']:.2f}")


def handle(bk, bname, cfg, wallet, trader, tr):
    token, cond = str(tr["token_id"]), tr["condition_id"]
    pid = f"{wallet}:{token}"
    base = {"time_utc": iso(tr["timestamp"]), "book": bname, "trader": trader, "title": tr.get("title", ""),
            "outcome": tr.get("outcome", ""), "trader_price": tr["price"], "condition_id": cond,
            "token_id": token, "event_slug": tr.get("event_slug", ""), "market_slug": tr.get("slug", ""),
            "tx": tr.get("transaction_hash", "")}
    if tr["side"] == "BUY":
        if pid in bk["positions"] or pid in bk["pending"]:
            return  # we only copy the first entry; adds are ignored
        by_record, wait_key = cfg.get("source") == "records", f"{bname}|{tr.get('transaction_hash', '')}|{token}"
        if by_record and any(k != wait_key and v["book"] == bname and v["wallet"] == wallet and str(v["tr"]["token_id"]) == token
                             for k, v in (_PF or {}).get("taker_wait", {}).items()):
            return  # an add while their first buy still waits for the taker check
        if not (C.MIN_ENTRY_PRICE <= tr["price"] <= C.MAX_ENTRY_PRICE):
            if by_record: bk.setdefault("seen", {}).setdefault(pid, tr["timestamp"])
            return
        if by_record and (pid in bk.get("seen", {}) or not tested_market(tr) or (wallet, (tr.get("event_slug") or "").split("-")[0])
                                               not in {(x["wallet"], x["sport"]) for x in good_records(cfg)}):
            return  # only their first buy of an outcome, in a sport where their record is good
        if not (cfg.get("min_price", 0) <= tr["price"] < cfg.get("max_price", 1)):
            return  # per-book price band (Dec 6: 50-65c entries were the only band near breakeven across traders)
        mi = market_info(cond, tr.get("event_slug"))
        if mi["category"] in cfg.get("exclude_categories", []):
            return
        sec = sectors.sector_of(tr.get("title"), tr.get("outcome"), tr.get("event_slug"), tr["price"], mi["category"])
        if sec in SECTORS_OFF:  # Dec 20 (user): sectors switched off on the dashboard's Sectors panel
            log_fill({**base, "action": "SKIP", "category": mi["category"], "note": f"sector off: {sec}"})
            return
        if (cfg.get("only_elections") or cfg.get("sports_only")) and not cfg.get("allow_elections"):
            from .scout import is_election
            if is_election(tr) != bool(cfg.get("only_elections")):
                return  # sports and election skill are judged separately
        bench.record(wallet, trader, tr, mi.get("game_start"))
        if cfg.get("slice_filter"):
            from .scout import slice_of
            sl = slice_of(tr)
            if sl in skip_slices(wallet):
                log_fill({**base, "action": "SKIP", "category": mi["category"],
                          "note": f"skipped: trader loses to the closing line in {sl}"})
                return
        if cfg.get("source") in C.SLICE_SOURCES:  # copy a trader only in the sports where the scout picked them
            sport = str(tr.get("event_slug") or "").split("-")[0]
            if sport not in {x["sport"] for x in load(os.path.join(C.STATE, cfg["source"] + ".json"), {}).get("slices", [])
                             if x["wallet"] == wallet}:
                return
        if cfg.get("bench"):
            benched, avg, n = bench.is_benched(wallet)
            if benched:
                log_fill({**base, "action": "SKIP", "category": mi["category"],
                          "note": f"benched: last {n} bets average {avg:+.1f}c vs the closing line"})
                return
        if cfg.get("pregame_only") or cfg.get("skip_in_game"):
            gs = mi.get("game_start") or ""
            try:
                gs = gs.replace(" ", "T").replace("Z", "+00:00")
                if re.search(r"[+-]\d\d$", gs):
                    gs += ":00"
                start = dt.datetime.fromisoformat(gs).timestamp()
            except ValueError:
                start = None  # no game start time (most non-sports markets)
            if start is None and cfg.get("pregame_only"):
                return  # can't tell pre-game from in-game
            if start is not None and (tr["timestamp"] >= start or (cfg.get("max_under") and now_ts() >= start)):
                return  # in-game when they traded, or by the time we saw it
            if cfg.get("min_minutes_before") and start is not None and start - tr["timestamp"] < 60 * cfg["min_minutes_before"]:
                return  # Dec 14: last-minute bets lose on US prices (research/us_wf: -4.6% vs -1.1%; kept traders -5.9% vs +5.0%)
            if cfg.get("min_hours_before") and (start is None or start - tr["timestamp"] < 3600 * cfg["min_hours_before"]):
                return  # early-bet book: only bets placed well before the game
        if wallet.lower() in C.DROPPED_WALLETS:
            return
        if cfg.get("trader_rules"):  # skip this trader's losing timing window / sport (Dec 7)
            rule = trader_rule(wallet)
            gs = (mi.get("game_start") or "").replace(" ", "T").replace("Z", "+00:00")
            if re.search(r"[+-]\d\d$", gs): gs += ":00"
            try: hrs = (dt.datetime.fromisoformat(gs).timestamp() - tr["timestamp"]) / 3600
            except ValueError: hrs = None
            timing = "no start" if hrs is None else "in-game" if hrs <= 0 else "same day" if hrs < 12 else "early"
            pre = (tr.get("event_slug") or "?").split("-")[0]
            sport = {"cs2": "esports", "lol": "esports", "val": "esports", "dota2": "esports", "atp": "tennis", "wta": "tennis"}.get(pre, pre)
            if timing in rule.get("skip_timing", []) or sport in rule.get("skip_sports", []):
                log_fill({**base, "action": "SKIP", "category": mi["category"], "note": f"trader rule: skip {timing if timing in rule.get('skip_timing', []) else sport}"})
                return
        if cfg.get("taker_only"):  # Dec 10 takentrades: skip fills where someone hit the trader's resting order
            try:
                tk = api.quick_taker(wallet, tr.get("transaction_hash", ""), cond) if by_record else None
                if tk is None: tk = api.is_taker_fill(wallet, tr.get("transaction_hash", ""), tr["timestamp"])
            except Exception as e:
                tk = print(f"[{bname}] {trader}: taker check failed, asked again next cycle: {e}")
            if tk is None:  # not indexed yet: re-check next cycle (Dec 10 fix: deciding after 8s skipped real taker trades)
                _PF.setdefault("taker_wait", {})[wait_key] = \
                    {"book": bname, "wallet": wallet, "trader": trader, "tr": tr}
                return
            if not tk:
                log_fill({**base, "action": "SKIP", "category": mi["category"], "note": "resting-order fill (not a trade they took)"})
                return
        if by_record:
            bk["seen"] = {**{k: t for k, t in bk.get("seen", {}).items() if now_ts() - t < 30 * 86400}, pid: tr["timestamp"]}
        if cfg.get("skip_if_other_side") and api.holds_other_side(wallet, cond, token):
            return
        if cfg.get("one_per_game") and any(p.get("event_slug") == base["event_slug"] for p in bk["positions"].values()):
            return
        if cfg.get("hot_7d_pnl") and trailing_pnl(wallet) > cfg["hot_7d_pnl"]:
            log_fill({**base, "action": "SKIP", "category": mi["category"], "note": "paused: trader on a hot week"})
            return
        if cfg.get("min_days_to_end"):
            try:
                end = dt.datetime.fromisoformat(mi["end_date"].replace("Z", "+00:00")).timestamp()
            except ValueError:
                return
            if (end - tr["timestamp"]) / 86400 < cfg["min_days_to_end"]:
                return
        if C.US_MODE:
            listed, us_mkt, _ = us_match(tr.get("event_slug"), tr.get("slug"), tr.get("outcome"))
            if not listed or us_mkt.startswith("(event listed"):
                log_fill({**base, "action": "SKIP", "category": mi["category"], "note": "not on Polymarket US"})
                return
        c_action, c_note, c_close = conflict.decide(_PF, bname, trader, {**tr, "event_slug": base["event_slug"],
                                                                          "title": base["title"], "outcome": base["outcome"]}) \
            if _PF is not None else ("none", "", [])
        if c_action == "skip":
            log_fill({**base, "action": "SKIP", "category": mi["category"], "note": c_note})
            return
        stake = cfg["stake"]
        if cfg.get("edge_sized"):
            stake *= trader_rule(wallet).get("stake_mult", 0.5)
        if cfg.get("losing_week_mult") and trailing_pnl(wallet) < 0:
            stake *= cfg["losing_week_mult"]
        conv_note = ""
        if cfg.get("conviction_sized"):  # Dec 14: bet more when the trader bets more than usual
            from . import conviction
            k, usd, med = conviction.size(wallet, token, tr["timestamp"])
            stake *= k
            conv_note = f"conviction {k:.2f}x (${usd:,.0f} vs usual ${med:,.0f})" if med else f"conviction {k:.2f}x (no usual size yet)"
        if cfg.get("dollar_sized"):  # Dec 22: stake follows the trader's dollars (paper only)
            from . import conviction
            usd = conviction.size(wallet, token, tr["timestamp"])[1]
            k = conviction.dollar_multiplier(usd, [conviction.mean_for(w) for w in book_wallets(bname, cfg)])
            stake *= k
            conv_note = f"dollar sized {k:.2f}x (${usd:,.0f})"
        stake = min(stake, bk["cash"])
        if stake < 1:
            log_fill({**base, "action": "SKIP", "category": mi["category"], "note": "out of paper cash"})
            return
        age_min = (now_ts() - tr["timestamp"]) / 60
        if age_min > C.MAX_TRADE_AGE_MIN:
            log_fill({**base, "action": "SKIP", "category": mi["category"],
                      "note": f"seen too late ({age_min:.0f} min after their trade)"})
            return
        if cfg.get("mode") == "maker":
            bk["cash"] -= stake  # reserve cash while the order rests
            bk["pending"][pid] = {**base, "wallet": wallet, "category": mi["category"], "bid": tr["price"],
                                  "budget": stake, "posted_ts": now_ts(), "trade_ts": tr["timestamp"],
                                  "outcome": base["outcome"]}
            return
        if cfg.get("us_price_gate"):
            # buy on Polymarket US only if its current ask is at or below what the trader paid
            _, _, usp = us_match(tr.get("event_slug"), tr.get("slug"), tr.get("outcome"))
            try:
                usp = float(usp)
            except (TypeError, ValueError):
                log_fill({**base, "action": "SKIP", "category": mi["category"], "note": "no US price for this outcome"})
                return
            if tr["price"] - usp > cfg.get("max_under", 1):
                log_fill({**base, "action": "SKIP", "category": mi["category"], "note": f"US price {usp:.3f} too far under trader's {tr['price']:.3f}: likely an empty book"})
                return
            tol = cfg.get("us_price_tolerance", 0.0)  # Dec 4: allow paying up to this much more than the trader
            if not (0 < usp <= tr["price"] + tol + 1e-9):
                log_fill({**base, "action": "SKIP", "category": mi["category"],
                          "note": f"US price {usp:.3f} above trader's {tr['price']:.3f}" + (f" {tol:+.2f}" if tol else "")})
                return
            fee_ps = mi["fee_rate"] * usp * (1 - usp)
            shares = stake / (usp + fee_ps)
            cost, fee = shares * usp, shares * fee_ps
        else:
            try:
                shares, cost, fee = fill_buy(token, tr["price"] - C.MAX_PRICE_DROP, tr["price"] + C.MAX_SLIPPAGE,
                                             stake, mi["fee_rate"])
            except Exception:
                shares = 0  # no order book (market closed / delisted)
        if shares < 1:
            log_fill({**base, "action": "SKIP", "category": mi["category"],
                      "note": "no liquidity near trader price (-3c/+2c)"})
            return
        us_listed, us_market, us_price = us_match(tr.get("event_slug"), tr.get("slug"), tr.get("outcome"))
        bk["cash"] -= cost + fee
        bk["fees"] += fee
        bk["positions"][pid] = {"wallet": wallet, "trader": trader, "title": base["title"],
                                "outcome": base["outcome"], "category": mi["category"], "condition_id": cond,
                                "token_id": token, "shares": shares, "cost": cost, "fee": fee,
                                "fee_rate": mi["fee_rate"], "opened_utc": base["time_utc"],
                                "trader_price": tr["price"], "event_slug": base["event_slug"]}
        log_fill({**base, "action": "BUY", "category": mi["category"], "our_price": round(cost / shares, 4),
                  "shares": round(shares, 2), "usdc": round(cost, 2), "fee": round(fee, 4),
                  "us_listed": us_listed, "us_market": us_market, "us_price": us_price,
                  **({"note": "; ".join(x for x in (c_note if c_action == "switch" else "", conv_note) if x)}
                     if (c_action == "switch" or conv_note) else {})})
        try:  # Dec 10: shadow log of pause rules for the live books (no bets are skipped by it)
            pauses.record(bname, trader, base, _pnl_cache.get(wallet, (0, None))[1] if cfg.get("hot_7d_pnl") else None)
        except Exception as e:
            print(f"pause log error: {e}")
        if bname in C.LIVE_BOOKS and cfg.get("us_price_gate"):  # Dec 15: real-money copy (dry run unless enabled)
            pick = _us_pick.get((tr.get("event_slug"), tr.get("slug"), tr.get("outcome")))
            if pick:
                bk["positions"][pid].update(us_slug=pick[0], us_long=pick[1])  # for cashout tracking
                try:
                    live_orders.buy(_PF, pid, {**base, "category": mi["category"]}, pick[0], pick[1], usp, log_fill, max_px=tr["price"] + min(tol, 0))
                except Exception as e:
                    print(f"real order error on {base['title']}: {e}")
                if pid in _PF["books"].get(live_orders.book_name(), {}).get("positions", {}):
                    save(PORTFOLIO, _PF)   # a crash later in the cycle must not lose a real bet
        for ob, opid, _ in c_close:  # switching sides: sell what we held from the other trader
            conflict.close(_PF, ob, opid, c_note, log_fill, iso, now_ts, fill_sell)
    elif tr["side"] == "SELL" and pid in bk["pending"]:
        o = bk["pending"].pop(pid)
        bk["cash"] += o["budget"]
        log_fill({**base, "action": "SKIP", "category": o["category"], "note": "limit cancelled: trader sold first"})
    elif tr["side"] == "SELL" and pid in bk["positions"]:
        p = bk["positions"][pid]
        remaining = api.position_size(wallet, cond, token)
        frac = min(1.0, float(tr["size"]) / (float(tr["size"]) + remaining)) if remaining >= 0 else 1.0
        if remaining < 1:
            frac = 1.0
        sh = p["shares"] * frac
        proceeds, fee, note = fill_sell(token, sh, tr["price"] - C.FALLBACK_EXIT_SLIPPAGE, p["fee_rate"])
        basis = (p["cost"] + p["fee"]) * frac
        pnl = proceeds - fee - basis
        bk["cash"] += proceeds - fee
        bk["fees"] += fee
        bk["realized_pnl"] += pnl
        p["shares"] -= sh
        p["cost"] *= 1 - frac
        p["fee"] *= 1 - frac
        log_fill({**base, "action": "SELL", "category": p["category"], "our_price": round(proceeds / sh, 4) if sh else "",
                  "shares": round(sh, 2), "usdc": round(proceeds, 2), "fee": round(fee, 4), "pnl": round(pnl, 2),
                  "note": f"trader sold {frac:.0%} of position. {note}".strip()})
        if p["shares"] < 0.01:
            del bk["positions"][pid]


_pnl_cache = {}


def trailing_pnl(wallet, days=7):
    """Trader's realized P&L over the last `days` (closed positions + ended-but-unredeemed losers). Cached 1h."""
    hit = _pnl_cache.get(wallet)
    if hit and now_ts() - hit[0] < 3600:
        return hit[1]
    cut = now_ts() - days * 86400
    closed = api.paged("positions", {"user": wallet, "status": "CLOSED", "sort_by": "TIMESTAMP", "limit": 500},
                       stop=lambda r: (r.get("last_event_at") or 0) < cut, max_rows=20000)
    pnl = sum(p.get("realized_pnl") or 0 for p in closed)
    opn = api.paged("positions", {"user": wallet, "sort_by": "TIMESTAMP", "limit": 500},
                    stop=lambda r: (r.get("last_event_at") or 0) < cut, max_rows=20000)
    today = iso(now_ts())[:10]
    for p in opn:
        if (p.get("end_date") or "9999")[:10] < today and (p.get("current_value") or 0) < 0.01:
            pnl -= (p.get("total_size") or 0) * (p.get("avg_price") or 0)
    _pnl_cache[wallet] = (now_ts(), pnl)
    tp = os.path.join(C.STATE, "trailing_pnl.json")   # for the dashboard's streak view
    seen = load(tp, {}); seen[wallet.lower()] = {"pnl": round(pnl), "utc": iso(now_ts())}; save(tp, seen)
    print(f"trailing {days}d P&L for {wallet[:8]}: ${pnl:,.0f}")
    return pnl


def check_limit(bk, bname, pid, o):
    """Fill a resting limit buy if anyone traded this outcome at or below our price after we posted."""
    fills = api.market_trades_since(o["condition_id"], o["posted_ts"])
    hit = [f for f in fills if str(f["token_id"]) == o["token_id"] and float(f["price"]) <= o["bid"] + 1e-9]
    if hit:
        shares = o["budget"] / o["bid"]
        avail = sum(float(f["size"]) for f in hit)
        shares = min(shares, avail)  # we can't fill more than traded through our price
        cost = shares * o["bid"]
        bk["cash"] += o["budget"] - cost  # release unused reservation
        first = min(f["timestamp"] for f in hit)
        us_listed, us_market, us_price = us_match(o.get("event_slug"), o.get("market_slug"), o.get("outcome"))
        bk["positions"][pid] = {"wallet": o["wallet"], "trader": o["trader"], "title": o["title"],
                                "outcome": o["outcome"], "category": o["category"], "condition_id": o["condition_id"],
                                "token_id": o["token_id"], "shares": shares, "cost": cost, "fee": 0.0,
                                "fee_rate": market_info(o["condition_id"], o.get("event_slug"))["fee_rate"],
                                "opened_utc": iso(first), "trader_price": o["bid"], "event_slug": o.get("event_slug", "")}
        del bk["pending"][pid]
        log_fill({**{k: o[k] for k in FILL_FIELDS if k in o}, "action": "BUY", "our_price": o["bid"],
                  "shares": round(shares, 2), "usdc": round(cost, 2), "fee": 0,
                  "note": f"limit filled {(first - o['trade_ts']) / 60:.0f} min after their trade",
                  "us_listed": us_listed, "us_market": us_market, "us_price": us_price})
    elif now_ts() - o["posted_ts"] > C.MAKER_ORDER_TTL_MIN * 60:
        bk["cash"] += o["budget"]
        del bk["pending"][pid]
        log_fill({**{k: o[k] for k in FILL_FIELDS if k in o}, "action": "SKIP",
                  "note": f"limit not filled within {C.MAKER_ORDER_TTL_MIN} min"})


def settle(bk, bname, pid, p, m):
    if not m or not m.get("closed"):
        return
    prices = api.outcome_prices(m)
    toks = json.loads(m.get("clobTokenIds") or "[]")
    if p["token_id"] not in toks or not prices:
        return
    px = prices[toks.index(p["token_id"])]
    if px not in (0.0, 1.0) and not (0.0 < px < 1.0 and m.get("umaResolutionStatus") == "resolved"):
        return  # closed but not final yet
    proceeds = p["shares"] * px
    pnl = proceeds - p["cost"] - p["fee"]
    bk["cash"] += proceeds
    bk["realized_pnl"] += pnl
    live_orders.credit(bk, p, pnl)
    log_fill({"time_utc": iso(now_ts()), "book": bname, "action": "SETTLE", "trader": p["trader"],
              "title": p["title"], "outcome": p["outcome"], "category": p["category"], "our_price": px,
              "shares": round(p["shares"], 2), "usdc": round(proceeds, 2), "pnl": round(pnl, 2),
              "condition_id": p["condition_id"], "token_id": p["token_id"], "event_slug": p.get("event_slug", "")})
    try:
        cashout.on_settle(bname, p, px, iso(now_ts()))
    except Exception as e:
        print(f"cashout log error: {e}")
    del bk["positions"][pid]


if __name__ == "__main__":
    import sys
    main(fast="--fast" in sys.argv)
