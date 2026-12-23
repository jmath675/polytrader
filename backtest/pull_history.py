"""Rebuild backtest/us_copies.csv.gz from Nov 2025 (first Polymarket US events) to now. Runs in GitHub Actions
(.github/workflows/backtest-history.yml); every step checkpoints to WORK, so a re-run resumes where it stopped.

1. US events ending in the window -> intl markets with $20k+ volume -> wallets making $100+ buys there (8+ events).
   Discovery covers the whole window, so traders who later stopped or went cold are included (less survivor bias).
2. Each wallet's taken trades (data-api /v2/trades is taker-only) -> first BUY per outcome.
3. Keep resolved, pre-game, one-sided, 15-85c, non-election entries; match to the US market (us_prices.match)
   and read the US ask 30s and 60s later from the US minute price history.

python -m backtest.pull_history [--since 2025-11-01] [--until YYYY-MM-DD] [--max-wallets 3000] [--hours 5.5]
"""
import argparse, bisect, datetime as dt, gzip, json, os, re, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--since", default="2025-11-01")
ap.add_argument("--until", default=None)
ap.add_argument("--max-wallets", type=int, default=2000)
ap.add_argument("--max-entries", type=int, default=8000, help="drop wallets with more entries (bots)")
ap.add_argument("--hours", type=float, default=5.5, help="stop cleanly after this long; re-run to resume")
ap.add_argument("--wide", action="store_true", help="the live scout's pool: each week's 3,000 most active wallets over 120 days")
ap.add_argument("--work", default=os.environ.get("BT_WORK", "bt_work"))
ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "us_copies.csv.gz"))
A = ap.parse_args()
os.makedirs(A.work, exist_ok=True)
os.environ.setdefault("POLY_CACHE", os.path.join(A.work, "http.sqlite"))  # settled US prices are cached here
from shared import api  # noqa: E402
from polytrader import scout as S, us_prices as U  # noqa: E402  (scout reads POLY_CACHE at import)
from polytrader.sectors import sector_of  # noqa: E402

T0, DEADLINE = time.time(), time.time() + A.hours * 3600
ts = lambda d: int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.timezone.utc).timestamp())
SINCE, UNTIL = ts(A.since), ts(A.until) if A.until else int(time.time()) - 2 * 86400
log = lambda *a: print(f"[{(time.time() - T0) / 60:5.1f}m]", *a, flush=True)
S._cache_db()


class OutOfTime(Exception):
    pass


def chunked(name, keys, fn, threads=16, chunk=1000, keep=lambda v: v):
    """{key: fn(key)} with results appended to WORK/name.jsonl.gz, so finished keys are skipped on a re-run."""
    path, done = os.path.join(A.work, name + ".jsonl.gz"), {}
    if os.path.exists(path):
        with gzip.open(path, "rt") as f:
            for line in f:
                try:
                    k, v = json.loads(line); done[k] = keep(v)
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
                    f.write(json.dumps([k, v]) + "\n"); done[k] = keep(v)
            log(f"{name}: {min(i + chunk, len(todo))}/{len(todo)}")
    return done


def step_events():
    path = os.path.join(A.work, "us_events.json")
    if not os.path.exists(path):
        evs = {}
        for a in range(SINCE, UNTIL, 30 * 86400):  # a month at a time: a year is past us_events' offset limit
            evs.update(S.us_events(a, min(a + 30 * 86400, UNTIL), full=True))
            log(f"events to {dt.datetime.fromtimestamp(a, dt.timezone.utc):%Y-%m-%d} + 30d: {len(evs)}")
        json.dump(evs, open(path, "w"))
    evs = json.load(open(path))
    slugs = sorted({i for s, cat in evs.items()  # early US slugs: "aec-" + game slug
                    if cat != "crypto" and not S.US_SKIP.match(s.removeprefix("aec-")) for i in api.intl_slugs(s.removeprefix("aec-"))})
    log(f"{len(evs)} US events, {len(slugs)} after dropping crypto/table tennis/e-sims")
    return slugs


def conds(s):
    d = S._get(f"{S.GAMMA}/events", {"slug": s})
    return [m["conditionId"] for m in (d[0].get("markets") or [] if d else [])
            if m.get("conditionId") and float(m.get("volume") or 0) >= S.US_MIN_VOL]


def buyers(c):
    d = S._get(f"{S.DATA}/trades", {"condition": c, "limit": 500, "filter_amount": 100, "filter_type": "CASH", "side": "BUY"}) or {}
    return sorted({r["proxy_wallet"] for r in d.get("data", [])})


def entries(w):
    S.FILL_CAP = 50_000
    es = S.entries_for(w, SINCE)
    return es if len(es) <= A.max_entries else []


def wide_pool(seen, top=3000, days=120):
    """Wallets the live scout would have looked at in some week: per Monday, the `top` wallets by US events in the last `days`,
    8+ events. Uses only the past of each week. seen: wallet -> {event slug ending in its date}."""
    day = {s: dt.date.fromisoformat(s[-10:]).toordinal() for ws in seen.values() for s in ws if re.fullmatch(r".*\d{4}-\d\d-\d\d", s)}
    past = {w: sorted(day[s] for s in ws if s in day) for w, ws in seen.items()}
    past, out = {w: d for w, d in past.items() if len(d) >= S.US_MIN_EVENTS}, set()
    a, b = (dt.datetime.fromtimestamp(t, dt.timezone.utc).date().toordinal() for t in (SINCE, UNTIL))
    for t in range(a + 30, b + 7, 7):
        n = {w: bisect.bisect_left(d, t) - bisect.bisect_left(d, t - days) for w, d in past.items()}
        out |= set(sorted((w for w in n if n[w] >= S.US_MIN_EVENTS), key=lambda w: -n[w])[:top])
    return sorted(out)


def slim(es, us, days=120):
    """The entries that could end up in the wide file, each with n120: all the wallet's entries in the `days` before it
    (the live scout skips wallets over PAIR_MAX_ENTRIES)."""
    t = sorted(e["timestamp"] for e in es)
    return [{**e, "n120": bisect.bisect_right(t, e["timestamp"]) - bisect.bisect_left(t, e["timestamp"] - days * 86400)}
            for e in es if e["event_slug"] in us and .15 <= e["price"] <= .85 and not e["other_side_held"]]


def pickable(keep, n=50, days=120):
    """Only trader x sport pairs with n+ bets inside some `days` window can ever be picked, so only those need prices."""
    by = {}
    for e in keep:
        by.setdefault((e["wallet"], e["event_slug"].split("-")[0]), []).append(e)
    out = []
    for es in by.values():
        t = sorted(e["timestamp"] for e in es)
        if any(t[i + n - 1] - t[i] <= days * 86400 for i in range(len(t) - n + 1)): out += es
    return out


def main():
    slugs = step_events()
    ev_conds = chunked("event_markets", slugs, conds)
    cond_ev = {c: s for s, cs in ev_conds.items() for c in cs}
    mk_buyers = chunked("market_buyers", sorted(cond_ev), buyers)
    seen = {}
    for c, ws in mk_buyers.items():
        for w in ws:
            seen.setdefault(w, set()).add(cond_ev[c])
    wallets = sorted((w for w in seen if len(seen[w]) >= S.US_MIN_EVENTS), key=lambda w: -len(seen[w]))[:A.max_wallets]
    if A.wide: wallets = wide_pool(seen)
    log(f"{len(seen)} wallets bet $100+; {len(wallets)} kept ({S.US_MIN_EVENTS}+ US events)")
    us = set(slugs)
    if A.wide: A.max_entries = 20_000  # the live cap is 6,000 per 120 days, applied later from n120
    ents = [e for es in chunked("wallet_entries", wallets, entries, threads=8, chunk=200,
                                     keep=(lambda es: slim(es, us)) if A.wide else (lambda es: es)).values() for e in es]
    cs = sorted({e["condition_id"] for e in ents})
    mk = {}
    for v in chunked("markets", [",".join(cs[i:i + 40]) for i in range(0, len(cs), 40)], lambda b: S.markets(b.split(","))).values():
        mk.update(v)
    log(f"{len(ents)} entries, {len(mk)} markets")
    keep = []
    for e in ents:
        m = mk.get(e["condition_id"])
        if not m or not S.copyable(e, m) or S.is_election(e) or e["timestamp"] > UNTIL:
            continue
        p = S.payout(e, m, time.time())
        gs = S.ts_of(m.get("game_start"))
        if p is None or gs is None:   # pre-game sports bets with a listed start only
            continue
        slug, side = U.match(e, m)
        if slug:
            keep.append({**e, "payout": p, "gs": gs, "us_slug": slug, "us_side": side,
                         "smt": "total" if "O/U" in str(e["title"]) else "spread" if str(e["title"]).lower().startswith("spread") else "ml"})
    if A.wide: keep = pickable(keep)
    log(f"{len(keep)} resolved pre-game entries matched to a US market")
    def outcome(e):  # outcome name from the cached market (entries don't store it)
        m = mk.get(e["condition_id"]) or {}
        try:
            toks, names = (json.loads(x) if isinstance(x, str) else x for x in (m["clob_token_ids"], m["outcomes"]))
            return names[[str(t) for t in toks].index(str(e["token_id"]))]
        except (KeyError, TypeError, ValueError, IndexError):
            return ""
    key = lambda e: f'{e["us_slug"]}|{e["us_side"]}|{e["timestamp"]}'
    asks = chunked("us_asks", [key(e) for e in keep],
                   lambda k: [U.us_ask(k.split("|")[0], k.split("|")[1], int(k.split("|")[2]) + d) for d in (30, 60)])
    df = pd.DataFrame([{"trader": e["wallet"][:10], "ts": e["timestamp"], "event": e["event_slug"],
                        "title": f'{str(e["event_slug"]).split("-")[0]} {e["smt"]}', "price": e["price"], "payout": e["payout"],
                        "sector": sector_of(e["title"], outcome(e), e["event_slug"], e["price"]),
                        "clv_c": None, "hours_before": round((e["gs"] - e["timestamp"]) / 3600, 2),
                        "us_ask30": asks[key(e)][0], "us_ask60": asks[key(e)][1],
                        **({"n120": e["n120"]} if A.wide else {})} for e in keep])
    if df.empty:
        raise SystemExit("no copies matched")
    df = df[df.us_ask30.notna()].copy()
    df["event"] = pd.factorize(df.event)[0]
    df.sort_values("ts").to_csv(A.out, index=False, compression="gzip")
    log(f"wrote {A.out}: {len(df)} copies, {df.trader.nunique()} traders, "
        f"{pd.Timestamp(df.ts.min(), unit='s'):%Y-%m-%d} to {pd.Timestamp(df.ts.max(), unit='s'):%Y-%m-%d}")


if __name__ == "__main__":
    try:
        main()
    except OutOfTime as x:
        log(f"out of time in step {x}; re-run to resume")
        raise SystemExit(3)
