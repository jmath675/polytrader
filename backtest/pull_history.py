"""Rebuild backtest/us_copies.csv.gz from Nov 2025 (first Polymarket US events) to now. Runs in GitHub Actions
(.github/workflows/backtest-history.yml); every step checkpoints to WORK, so a re-run resumes where it stopped.

1. US events ending in the window -> intl markets with $20k+ volume -> wallets making $100+ buys there (8+ events).
   Discovery covers the whole window, so traders who later stopped or went cold are included (less survivor bias).
2. Each wallet's taken trades (data-api /v2/trades is taker-only) -> first BUY per outcome.
3. Keep resolved, pre-game, one-sided, 15-85c, non-election entries; match to the US market (us_prices.match)
   and read the US ask 30s and 60s later from the US minute price history.

python -m backtest.pull_history [--since 2025-11-01] [--until YYYY-MM-DD] [--max-wallets 3000] [--hours 5.5]
--wide --add --out <file> tops up a saved file. --sides --out <file> adds the other side's price to its rows. Data list: MAP.md, "Copy-trading test data".
"""
import argparse, bisect, collections, datetime as dt, gzip, json, os, re, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--since", default="2025-11-01")
ap.add_argument("--until", default=None)
ap.add_argument("--max-wallets", type=int, default=2000)
ap.add_argument("--max-entries", type=int, default=8000, help="drop wallets with more entries (bots)")
ap.add_argument("--hours", type=float, default=5.5, help="stop cleanly after this long; re-run to resume")
ap.add_argument("--wide", action="store_true", help="the live scout's pool: each week's 3,000 most active wallets over 120 days")
ap.add_argument("--leans", action="store_true", help="--wide plus each week's 300 most active pre-game bettors per sport and bet type")
ap.add_argument("--intl", action="store_true", help="--wide before Polymarket US existed: international sports events, copied at the trader's own price")
ap.add_argument("--add", action="store_true", help="with --wide: price only the bets missing from --out and append them (re-reads 4 months of trader lists)")
ap.add_argument("--sides", action="store_true", help="fill the SIDE_COLS prices of the rows already in --out, nothing else changes")
ap.add_argument("--work", default=os.environ.get("BT_WORK", "bt_work"))
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "us_copies.csv.gz"))
A = ap.parse_args()
A.wide |= A.leans or A.intl or A.add or A.sides
SIDE_COLS = {"us_opp30": ("other", 30), "us_before": ("own", -60), "us_5m": ("own", 300)}   # the other side's ask 30s after the trader; our side's ask 60s before and 5 min after
assert not (A.add and (A.leans or A.intl)), "--add only works on the --wide file"
os.makedirs(A.work, exist_ok=True)
os.environ.setdefault("POLY_CACHE", os.path.join(A.work, "http.sqlite"))  # settled US prices are cached here
from shared import api  # noqa: E402
from polytrader import scout as S, us_prices as U  # noqa: E402  (scout reads POLY_CACHE at import)
from backtest.engine import drop_postponed, first_quote_after, gate  # noqa: E402
from polytrader.sectors import sector_of, sport_of  # noqa: E402

T0, DEADLINE = time.time(), time.time() + A.hours * 3600
ts = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())
SINCE, UNTIL = ts(A.since), ts(A.until) if A.until else int(time.time()) - 2 * 86400
OLD = pd.read_csv(A.out) if A.add or A.sides else None
if A.add: SINCE = int(OLD.ts.max()) - 120 * 86400   # the live rule scores 120 days, so a newly pickable pair needs that much
log = lambda *a: print(f"[{(time.time() - T0) / 60:5.1f}m]", *a, flush=True)
S._cache_db()


class OutOfTime(Exception):
    pass


def chunked(name, keys, fn, threads=16, chunk=1000):
    """{key: fn(key)} with results appended to WORK/name.jsonl.gz, so finished keys are skipped on a re-run."""
    path, done = os.path.join(A.work, name + ".jsonl.gz"), {}
    if os.path.exists(path):
        with gzip.open(path, "rt") as f:
            for line in f:
                try:
                    k, v = json.loads(line); done[k] = v
                except ValueError:
                    pass  # a line cut off by a timeout
    todo = [k for k in dict.fromkeys(keys) if k not in done]
    log(f"{name}: {len(done)} done, {len(todo)} to go")
    with ThreadPoolExecutor(threads) as ex:
        for i in range(0, len(todo), chunk):
            if time.time() > DEADLINE:
                raise OutOfTime(name)
            part = todo[i:i + chunk]
            res = list(ex.map(fn, part))
            with gzip.open(path, "at") as f:
                for k, v in zip(part, res):
                    f.write(json.dumps([k, v]) + "\n"); done[k] = v
            log(f"{name}: {min(i + chunk, len(todo))}/{len(todo)}")
    return done


def step_events():
    if A.intl:
        def day(a):
            out, off = [], 0
            while True:
                q = S._get(f"{S.GAMMA}/events", {"tag_slug": "sports", "closed": "true", "limit": 500, "offset": off,
                                                 "end_date_min": f"{dt.datetime.fromtimestamp(a, dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}",
                                                 "end_date_max": f"{dt.datetime.fromtimestamp(a + 86400, dt.timezone.utc):%Y-%m-%dT%H:%M:%SZ}"}) or []
                out += [e["slug"] for e in q if re.search(r"-\d{4}-\d\d-\d\d$", e["slug"]) and not S.US_SKIP.match(e["slug"])]
                if not q: return out
                off += len(q)
        return sorted({s for ss in chunked("intl_events", list(range(SINCE, UNTIL, 86400)), day).values() for s in ss})
    path = os.path.join(A.work, "us_events.json")
    if not os.path.exists(path):
        evs = {}
        for a in range(SINCE, UNTIL, 30 * 86400):  # a month at a time: a year is past us_events' offset limit
            evs.update(S.us_events(a, min(a + 30 * 86400, UNTIL)))
            log(f"events to {dt.datetime.fromtimestamp(a, dt.timezone.utc):%Y-%m-%d} + 30d: {len(evs)}")
        json.dump(evs, open(path, "w"))
    evs = json.load(open(path))
    slugs = sorted({i for s, cat in evs.items()  # early US slugs: "aec-" + game slug
                    if cat != "crypto" and not S.US_SKIP.match(s.removeprefix("aec-")) for i in api.intl_slugs(s.removeprefix("aec-"))})
    log(f"{len(evs)} US events, {len(slugs)} after dropping crypto/table tennis/e-sims")
    return slugs


def smt(title):
    return "total" if "O/U" in str(title) else "spread" if str(title).lower().startswith("spread") else "ml"


def conds_leans(s):
    """[condition, game start, bet type]. Game spreads and totals trade less than moneylines, so $5k of volume is enough."""
    d = S._get(f"{S.GAMMA}/events", {"slug": s})
    out = []
    for m in (d[0].get("markets") or [] if d else []):
        t, v = m.get("question") or "", float(m.get("volume") or 0)
        game = t.lower().startswith("spread") or ("O/U" in t and " vs" in t)
        if m.get("conditionId") and v >= (5_000 if game else S.US_MIN_VOL):
            out.append([m["conditionId"], S.ts_of(m.get("gameStartTime")), smt(t) if game or "O/U" not in t else "prop"])
    return out


def buyers_leans(c, start, pages=5):
    """[wallets in the newest 500 buys (what --wide sees), wallets that bought before the game]. On big games the newest 500
    are all in-game, so page back to the start."""
    p = {"condition": c, "limit": 1000, "filter_amount": 100, "filter_type": "CASH", "side": "BUY"}
    new, pre = None, set()
    for _ in range(pages):
        d = S._get(f"{S.DATA}/trades", p) or {}
        rows = d.get("data", [])
        if new is None: new = {r["proxy_wallet"] for r in rows[:500]}
        pre |= {r["proxy_wallet"] for r in rows if start and r["timestamp"] < start}
        cur = (d.get("pagination") or {}).get("next_cursor")
        if not rows or not cur or not d["pagination"].get("has_more") or len(pre) >= 500: break
        p["cursor"] = cur
    return [sorted(new), sorted(pre)]


def conds(s):
    d = S._get(f"{S.GAMMA}/events", {"slug": s})
    return [m["conditionId"] for m in (d[0].get("markets") or [] if d else [])
            if m.get("conditionId") and float(m.get("volume") or 0) >= S.US_MIN_VOL]


def buyers(c):
    d = S._get(f"{S.DATA}/trades", {"condition": c, "limit": 500, "filter_amount": 100, "filter_type": "CASH", "side": "BUY"}) or {}
    return sorted({r["proxy_wallet"] for r in d.get("data", [])})


def entries(w):
    S.FILL_CAP = 50_000
    es = S.entries_for(w, SINCE - 120 * 86400 * A.add, UNTIL if A.intl else None)   # --add: n120 needs the 120 days before
    return es if len(es) <= A.max_entries else []


def wide_pool(seen, top=3000, days=120):
    """Wallets the live scout would have looked at in some week: per Monday, the `top` wallets by US events in the last `days`,
    8+ events. Uses only the past of each week. seen: wallet -> {event slug ending in its date}."""
    day = {s: dt.date.fromisoformat(s[-10:]).toordinal() for ws in seen.values() for s in ws if re.fullmatch(r".*\d{4}-\d\d-\d\d", s)}
    past = {w: sorted(day[s] for s in ws if s in day) for w, ws in seen.items()}
    past, out = {w: d for w, d in past.items() if len(d) >= S.US_MIN_EVENTS}, set()
    a, b = (dt.datetime.fromtimestamp(t, dt.timezone.utc).date().toordinal() for t in (SINCE, UNTIL))
    for t in range(a + (days if A.add else 30), b + 7, 7):
        n = {w: bisect.bisect_left(d, t) - bisect.bisect_left(d, t - days) for w, d in past.items()}
        out |= set(sorted((w for w in n if n[w] >= S.US_MIN_EVENTS), key=lambda w: -n[w])[:top])
    return sorted(out)


def lean_pool(pre, top=300, days=120):
    """Specialists: per Monday, the `top` wallets by pre-game bets in the last `days` for each sport and bet type, 8+ each.
    pre: wallet -> {(event slug ending in its date, bet type)}."""
    by = {}
    for w, evs in pre.items():
        for s, t in evs:
            if re.fullmatch(r".*\d{4}-\d\d-\d\d", s):
                by.setdefault((sport_of(s), t), {}).setdefault(w, []).append(dt.date.fromisoformat(s[-10:]).toordinal())
    out, (a, b) = set(), (dt.datetime.fromtimestamp(t, dt.timezone.utc).date().toordinal() for t in (SINCE, UNTIL))
    for ws in by.values():
        ws = {w: sorted(d) for w, d in ws.items() if len(d) >= S.US_MIN_EVENTS}
        for t in range(a + 30, b + 7, 7):
            n = {w: bisect.bisect_left(d, t) - bisect.bisect_left(d, t - days) for w, d in ws.items()}
            out |= set(sorted((w for w in n if n[w] >= S.US_MIN_EVENTS), key=lambda w: -n[w])[:top])
    return out


def slim(es, us, days=120):
    """The entries that could end up in the wide file, each with n120: all the wallet's entries in the `days` before it
    (the live scout skips wallets over PAIR_MAX_ENTRIES)."""
    t = sorted(e["timestamp"] for e in es)
    ok = [e for e in es if e["event_slug"] in us and .15 <= e["price"] <= .85 and not e["other_side_held"]]
    n = collections.Counter(sport_of(e["event_slug"]) for e in ok)   # under 30 in a sport can never be picked (see pickable)
    return [{**e, "n120": bisect.bisect_right(t, e["timestamp"]) - bisect.bisect_left(t, e["timestamp"] - days * 86400)}
            for e in ok if A.add or n[sport_of(e["event_slug"])] >= 30]


def pickable(keep, n=50, days=120, lean_n=0):
    """Only trader x sport pairs with n+ bets inside some `days` window can ever be picked, so only those need prices.
    lean_n: also keep a pair with lean_n+ such bets in one lean (e["sector"])."""
    by = {}
    for e in keep:
        by.setdefault((e["wallet"], e["event_slug"].split("-")[0]), []).append(e)
    out = []
    for es in by.values():
        groups = [(n, es)] + [(lean_n, [e for e in es if e["sector"] == x]) for x in ({e["sector"] for e in es} if lean_n else ())]
        for k, g in groups:
            t = sorted(e["timestamp"] for e in g)
            if any(t[i + k - 1] - t[i] <= days * 86400 for i in range(len(t) - k + 1)):
                out += es
                break
    return out


clv = U.clv   # the live scout scores closing prices the same way


def row_key(e):
    """(trader, ts, price, sport + bet type), the columns a saved row and a fresh entry share."""
    return e["wallet"][:10], int(e["timestamp"]), round(float(e["price"]), 6), f'{str(e["event_slug"]).split("-")[0]} {e["smt"]}'


def saved_rows(old):
    """{row_key: the game numbers it has} of a saved file."""
    saved = {}
    for t, s, p, k, ev in zip(old.trader, old.ts, old.price, old.title, old.event):
        saved.setdefault((t, int(s), round(float(p), 6), k), set()).add(int(ev))
    return saved


def split_new(keep, picked, old):
    """[entries to add, {event slug: its number in old}]. Adds the picked pairs' bets and new bets of pairs already in old."""
    saved = saved_rows(old)
    pairs = set(zip(old.trader, old.title.str.split().str[0])) | {(e["wallet"][:10], e["event_slug"].split("-")[0]) for e in picked}
    count = collections.Counter(map(row_key, keep))
    ids = {e["event_slug"]: next(iter(saved[row_key(e)])) for e in keep   # keys shared by two games can't tell which is which
           if count[row_key(e)] == 1 and len(saved.get(row_key(e), ())) == 1}
    return [e for e in keep if row_key(e) not in saved and (e["wallet"][:10], e["event_slug"].split("-")[0]) in pairs], ids


def number_events(slugs, ids, start):
    """Event numbers for slugs: the saved game's number, else a new one from start."""
    ids = dict(ids)
    for s in slugs:
        if s not in ids: ids[s] = start; start += 1
    return [ids[s] for s in slugs]


def side_prices(keep):
    """{key: [the SIDE_COLS prices]}. One window holds both sides of the market, so after us_asks these come from the cache."""
    opp = {"long": "short", "short": "long"}
    key = lambda e: f'{e["us_slug"]}|{e["us_side"]}|{e["timestamp"]}'
    def get(k):
        slug, side, t = k.split("|")
        return [U.us_ask(slug, side if who == "own" else opp[side], int(t) + d) for who, d in SIDE_COLS.values()]
    return chunked("us_sides", [key(e) for e in keep], get, threads=32)


def fill_sides(old, keep, sides):
    """old plus SIDE_COLS. Rows whose key fits two bets stay empty."""
    new = pd.DataFrame([[*row_key(e), *sides[f'{e["us_slug"]}|{e["us_side"]}|{e["timestamp"]}']] for e in keep], columns=["trader", "ts", "price", "title", *SIDE_COLS])
    new = new.drop_duplicates(["trader", "ts", "price", "title"], keep=False)
    k = old.assign(price=old.price.round(6))[["trader", "ts", "price", "title"]]
    got = k.merge(new, how="left", on=["trader", "ts", "price", "title"], validate="m:1")
    dup = k.duplicated(keep=False).values
    return old.assign(**{c: got[c].astype(float).mask(dup).values for c in SIDE_COLS})


def main_sides():
    want = saved_rows(OLD)
    w = pd.read_csv(os.path.join(os.path.dirname(A.out), "copy_wallets.csv.gz"))
    wallets = sorted(w[w.trader.isin(set(OLD.trader))].wallet)
    A.max_entries = 20_000
    mine = lambda w: [e for e in entries(w) if row_key({**e, "smt": smt(e["title"])}) in want]
    ents = [e for es in chunked("wallet_entries", wallets, mine, chunk=200).values() for e in es]
    cs = sorted({e["condition_id"] for e in ents})
    mk = {}
    for v in chunked("markets", [",".join(cs[i:i + 40]) for i in range(0, len(cs), 40)], lambda b: S.markets(b.split(","))).values(): mk.update(v)
    log(f"{len(ents)} of {len(OLD)} saved rows found again")
    with ThreadPoolExecutor(16) as ex: list(ex.map(U.us_event, {e["event_slug"] for e in ents}))
    keep = []
    for e in ents:
        slug, side = U.match(e, mk.get(e["condition_id"]))
        if slug: keep.append({**e, "us_slug": slug, "us_side": side, "smt": smt(e["title"])})
    df = fill_sides(OLD, keep, side_prices(keep))
    df.to_csv(A.out, index=False, compression="gzip")
    log(f"wrote {A.out}: other side's price on {df.us_opp30.notna().mean():.1%} of {len(df)} rows")


def main():
    if A.sides: return main_sides()
    slugs = step_events()
    ev_conds = chunked("event_markets", slugs, conds_leans if A.leans else conds)
    seen, pre = {}, {}
    if A.leans:
        info = {c: (s, gs, t) for s, cs in ev_conds.items() for c, gs, t in cs}
        for c, (new, early) in chunked("market_buyers", sorted(info), lambda c: buyers_leans(c, info[c][1])).items():
            for w in new: seen.setdefault(w, set()).add(info[c][0])
            for w in early if info[c][2] != "prop" else (): pre.setdefault(w, set()).add((info[c][0], info[c][2]))
    else:
        cond_ev = {c: s for s, cs in ev_conds.items() for c in cs}
        for c, ws in chunked("market_buyers", sorted(cond_ev), buyers).items():
            for w in ws:
                seen.setdefault(w, set()).add(cond_ev[c])
    wallets = sorted((w for w in seen if len(seen[w]) >= S.US_MIN_EVENTS), key=lambda w: -len(seen[w]))[:A.max_wallets]
    if A.wide: wallets = wide_pool(seen)
    if A.add:
        old = set(OLD.trader)
        wallets = sorted(set(wallets) | {w for w in seen if w[:10] in old})
    if A.leans:
        extra = lean_pool(pre) - set(wallets)
        log(f"{len(wallets)} wallets as in --wide, {len(extra)} more specialists")
        wallets = sorted(set(wallets) | extra)
    log(f"{len(seen)} wallets bet $100+; {len(wallets)} kept ({S.US_MIN_EVENTS}+ US events)")
    us = set(slugs)
    if A.wide: A.max_entries = 20_000  # the live cap is 6,000 per 120 days, applied later from n120
    get = (lambda w: slim(entries(w), us)) if A.wide else entries   # slim before saving: a full year of raw entries is too big
    ents = [e for es in chunked("wallet_entries", wallets, get, threads=8, chunk=200).values() for e in es]
    cs = sorted({e["condition_id"] for e in ents})
    mk = {}
    for v in chunked("markets", [",".join(cs[i:i + 40]) for i in range(0, len(cs), 40)], lambda b: S.markets(b.split(","))).values():
        mk.update(v)
    log(f"{len(ents)} entries, {len(mk)} markets")
    keep = []
    saved = saved_rows(OLD) if A.add else {}   # already matched and priced
    if not A.intl:   # fetch the US events side by side; match() below then reads them from memory
        with ThreadPoolExecutor(16) as ex:
            list(ex.map(U.us_event, {e["event_slug"] for e in ents if row_key({**e, "smt": smt(e["title"])}) not in saved}))
    for e in ents:
        m = mk.get(e["condition_id"])
        if not m or not S.copyable(e, m) or S.is_election(e) or e["timestamp"] > UNTIL:
            continue
        p = S.payout(e, m, time.time())
        gs = S.ts_of(m.get("game_start"))
        if p is None or gs is None:   # pre-game sports bets with a listed start only
            continue
        done = row_key({**e, "smt": smt(e["title"])}) in saved
        slug, side = (e["condition_id"], str(e["token_id"])) if A.intl or done else U.match(e, m)
        if slug:
            keep.append({**e, "payout": p, "gs": gs, "us_slug": slug, "us_side": side,
                         "smt": smt(e["title"])})
    def outcome(e):  # outcome name from the cached market (entries don't store it)
        m = mk.get(e["condition_id"]) or {}
        try:
            toks, names = (json.loads(x) if isinstance(x, str) else x for x in (m["clob_token_ids"], m["outcomes"]))
            return names[[str(t) for t in toks].index(str(e["token_id"]))]
        except (KeyError, TypeError, ValueError, IndexError):
            return ""
    for e in keep: e["sector"] = sector_of(e["title"], outcome(e), e["event_slug"], e["price"])
    if A.add: keep, ids = split_new(keep, pickable(keep), OLD)
    elif A.wide: keep = pickable(keep, lean_n=30 if A.leans else 0)
    log(f"{len(keep)} resolved pre-game entries matched to a US market")
    key = lambda e: f'{e["us_slug"]}|{e["us_side"]}|{e["timestamp"]}'
    asks = {key(e): [e["price"]] * 2 for e in keep} if A.intl else chunked("us_asks", [key(e) for e in keep],
                   lambda k: [U.us_ask(k.split("|")[0], k.split("|")[1], int(k.split("|")[2]) + d) for d in (30, 60)])
    # closing mid of our side 2 min before the start, minus our ask 30s after the trader. Books wider than 6c are left out
    ck = lambda e: f'{e["us_slug"]}|{e["us_side"]}|{int(e["gs"]) - 120}'
    opp = {"long": "short", "short": "long"}
    closes = {ck(e): [None, None] for e in keep} if A.intl else chunked("us_closes", [ck(e) for e in keep],
                     lambda k: [U.us_ask(k.split("|")[0], s, int(k.split("|")[2])) for s in (k.split("|")[1], opp[k.split("|")[1]])])
    sides = {} if A.intl else side_prices(keep)
    df = pd.DataFrame([{"trader": e["wallet"][:10], "ts": e["timestamp"], "event": e["event_slug"],
                        "title": f'{str(e["event_slug"]).split("-")[0]} {e["smt"]}', "price": e["price"], "payout": e["payout"],
                        "sector": e["sector"],
                        "clv_c": clv(asks[key(e)][0], *closes[ck(e)]), "hours_before": round((e["gs"] - e["timestamp"]) / 3600, 2),
                        "us_ask30": asks[key(e)][0], "us_ask60": asks[key(e)][1],
                        **({"n120": e["n120"]} if A.wide else {}), **dict(zip(SIDE_COLS, sides.get(key(e), [])))} for e in keep])
    if df.empty:
        if A.add: return log("nothing new")
        raise SystemExit("no copies matched")
    df = df[df.us_ask30.notna()].copy()
    df["event"] = number_events(list(df.event), ids, int(OLD.event.max()) + 1) if A.add else pd.factorize(df.event)[0]
    if A.add:
        log(f"{len(df)} new copies")
        df = pd.concat([OLD, df[[c for c in df if c in OLD or c == "clv_c"]]])
    if A.leans:   # only rows a backtest can use, to keep the file small
        df = first_quote_after(drop_postponed(df))
        df = df[gate(df.assign(ask=df.us_ask30))].drop(columns=["us_ask60"])
    df.sort_values("ts").to_csv(A.out, index=False, compression="gzip")
    path = os.path.join(os.path.dirname(A.out), "copy_wallets.csv.gz")   # files hold 10-character trader ids; the API needs full wallets
    full = pd.DataFrame(sorted({(e["wallet"][:10], e["wallet"]) for e in keep}), columns=["trader", "wallet"])
    if os.path.exists(path): full = pd.concat([pd.read_csv(path), full]).drop_duplicates().sort_values("wallet")
    full.to_csv(path, index=False)
    log(f"wrote {A.out}: {len(df)} copies, {df.trader.nunique()} traders, "
        f"{pd.Timestamp(df.ts.min(), unit='s'):%Y-%m-%d} to {pd.Timestamp(df.ts.max(), unit='s'):%Y-%m-%d}")


if __name__ == "__main__":
    try:
        main()
    except OutOfTime as x:
        log(f"out of time in step {x}; re-run to resume")
        raise SystemExit(3)
