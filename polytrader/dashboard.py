"""Metrics dashboard: one self-contained HTML page built from state/fills.csv, state/portfolio.json
and state/clv_signals.csv. Aggregates by Pacific-time day; the page rolls days up to weeks and months.

    python -m polytrader.dashboard [out.html]      (default: dashboard/index.html)

run.yml rebuilds it about every 30 minutes and publishes it to the gh-pages branch (GitHub Pages).
"""
import csv
import datetime as dt
import json
import os
import re
import sys
from collections import defaultdict
from zoneinfo import ZoneInfo

from . import config as C, live_orders, sectors as SEC

TZ = ZoneInfo("America/Los_Angeles")
HERE = os.path.dirname(os.path.abspath(__file__))
_day_cache = {}


def pt_day(ts):
    """'YYYY-MM-DD HH:MM' UTC -> Pacific date string. Cached per hour (the date only changes on the hour)."""
    key = ts[:13]
    d = _day_cache.get(key)
    if d is None:
        t = dt.datetime.strptime(key, "%Y-%m-%d %H").replace(tzinfo=dt.timezone.utc)
        d = _day_cache[key] = t.astimezone(TZ).strftime("%Y-%m-%d")
    return d


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def skip_reason(note):
    """Collapse per-price skip notes ('US price 0.54 above trader's 0.53') into one bucket."""
    n = (note or "").strip()
    n = re.sub(r"\d+\.\d+", "x", n)
    n = re.sub(r"\d+%", "x%", n)
    return n[:60] or "(no reason)"


def book_notes():
    """The comment block right above each book in config.py, as a short description."""
    src = open(os.path.join(HERE, "config.py")).read().splitlines()
    notes, block = {}, []
    for line in src:
        s = line.strip()
        if s.startswith("#"):
            block.append(s.lstrip("# ").strip())
            continue
        m = re.match(r'"([a-z0-9_]+)":\s*\{', s)
        if m and m.group(1) in C.BOOKS:
            notes[m.group(1)] = " ".join(block)[:400]
        if s:
            block = []
    return notes


def midpoints(tokens):
    """Current midpoint per token from the public CLOB (batched). Missing on any error."""
    out = {}
    if os.environ.get("DASHBOARD_OFFLINE"):
        return out
    import requests
    toks = sorted(set(tokens))
    for i in range(0, len(toks), 200):
        try:
            r = requests.post("https://clob.polymarket.com/midpoints", timeout=30,
                              json=[{"token_id": t} for t in toks[i:i + 200]])
            r.raise_for_status()
            out.update({k: float(v) for k, v in r.json().items()})
        except Exception as e:
            print("dashboard: midpoints failed:", e)
    return out


def sport(r):
    """nba, cbb, soccer... for a fill or a position; other for politics, crypto and the like."""
    return "other" if r.get("category") in SEC.NONSPORTS else SEC.sport_of(r.get("event_slug"))


def open_bets(pf):
    mc_path = os.path.join(C.STATE, "market_cache.json")
    mc = json.load(open(mc_path)) if os.path.exists(mc_path) else {}
    rows = []
    for name, bk in pf["books"].items():
        for p in bk.get("positions", {}).values():
            if not p.get("shares"):
                continue
            gs = (mc.get(p.get("condition_id")) or {}).get("game_start") or ""
            rows.append([name, p.get("trader", ""), p.get("title", ""), p.get("outcome", ""), p.get("opened_utc", ""),
                         gs[:16], round(p["cost"] / p["shares"], 4), round(p["cost"] + p.get("fee", 0), 2),
                         round(p["shares"], 2), str(p.get("token_id", "")), sport(p)])
    mids = midpoints(r[9] for r in rows)
    for r in rows:
        r[9] = mids.get(r[9])
    return rows


FORM_WIN = 50   # Dec 4 status_grid.py: best pause rule was "last 50 copy results below 0% ROI"


def trader_form(seqs):
    """Each trader's recent copy form: from their live book when they have 20+ closes there, else the book with the most."""
    out = []
    live = getattr(C, "LIVE_BOOKS", {})
    roi = lambda s: (sum(x[1] for x in s) / b) if (b := sum(x[2] for x in s)) > 0 else None
    for t, bks in seqs.items():
        lv = [kv for kv in bks.items() if kv[0] in live and len(kv[1]) >= 20]
        book, seq = max(lv or bks.items(), key=lambda kv: len(kv[1]))
        if len(seq) < 20:
            continue
        seq.sort()
        prev = seq[:-25][-FORM_WIN:]   # the same window 25 closed bets earlier, for the trend
        res = [1 if x[1] > 0 else -1 if x[1] < 0 else 0 for x in seq]
        run = 0
        for r in reversed(res):
            if r == 0 or (run and (r > 0) != (run > 0)):
                break
            run += r
        spark = [roi(seq[max(0, i - FORM_WIN + 1):i + 1]) for i in range(max(19, len(seq) - 40), len(seq))]
        out.append({"trader": t, "book": book, "n": len(seq), "win": min(FORM_WIN, len(seq)),
                    "roi": roi(seq[-FORM_WIN:]), "roi_before": roi(prev) if len(prev) >= 20 else None,
                    "roi_all": roi(seq), "last": res[-12:], "run": run,
                    "spark": [None if v is None else round(v, 4) for v in spark], "last_close": seq[-1][0]})
    return out


def hot_weeks():
    """Books that pause a trader after a hot week: threshold, and the trader's latest trailing 7-day P&L (from run.py)."""
    seen = load_json(os.path.join(C.STATE, "trailing_pnl.json"), {})
    out = {}
    for name, cfg in C.BOOKS.items():
        if not cfg.get("hot_7d_pnl"):
            continue
        for w, t in (cfg.get("wallets") or {}).items():
            x = out.setdefault(t, {"trader": t, "threshold": cfg["hot_7d_pnl"], "books": [], "pnl": None, "as_of": None})
            x["books"].append(name)
            if seen.get(w.lower()):
                x["pnl"], x["as_of"] = seen[w.lower()]["pnl"], seen[w.lower()]["utc"]
    return list(out.values())


CONV_BUCKETS = ["Smaller than usual (0.5-0.8x)", "About usual (0.8-1.25x)", "Bigger (1.25-2x)", "Much bigger (2x, capped)"]


def conv_bucket(k):
    return CONV_BUCKETS[0 if k < 0.8 else 1 if k < 1.25 else 2 if k < 1.999 else 3]


def load_json(path, default):
    try:
        with open(path) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


REAL_WHY = {"real": "Real-money orders on Polymarket US, copied from the live books.",
            "real_dry": "Dry run of the real-money path: what we would have bought on the live US order book. No money."}


def build():
    pf = json.load(open(os.path.join(C.STATE, "portfolio.json")))
    # per (book, day): buys, buy_usd, closes, basis, pnl, wins, fees, skips, lim_fill, lim_res
    # + sum pnl^2, basis^2, pnl*basis per close (for the ROI uncertainty range)
    daily = defaultdict(lambda: [0, 0.0, 0, 0.0, 0.0, 0, 0.0, 0, 0, 0, 0.0, 0.0, 0.0])
    # per (book, trader, day): same fields as daily
    tdaily = defaultdict(lambda: [0, 0.0, 0, 0.0, 0.0, 0, 0.0, 0, 0, 0, 0.0, 0.0, 0.0])
    by_sport = defaultdict(lambda: [0, 0.0, 0.0])   # (book, sport, day) -> closes, basis, pnl
    skips = defaultdict(lambda: defaultdict(int))   # (book) -> reason -> n
    first = last = None
    seqs = defaultdict(lambda: defaultdict(list))   # trader -> book -> [(time, pnl, basis)] for the streak view
    cs = getattr(C, "CURRENT_STRATEGY", None) or {}
    since = cs.get("since_utc") or "9999"
    # Dec 15 (user): the Live tab shows only real-money trades (book "real"); all paper books are Testing.
    live_b, live_t = set(getattr(C, "LIVE_BOOKS", {})), set(getattr(C, "LIVE_TRADERS", ()))
    cur_keys, real_t = set(), set()
    cur = {"buys": 0, "skips": 0, "closes": 0, "pnl": 0.0, "basis": 0.0, "wins": 0, "pp": 0.0, "bb": 0.0, "pb": 0.0}
    sp = getattr(C, "SPOTLIGHT", None)
    sp_acc = defaultdict(lambda: {"buys": 0, "buy_usd": 0.0, "closes": 0, "pnl": 0.0, "basis": 0.0, "wins": 0, "pp": 0.0, "bb": 0.0, "pb": 0.0})
    sp_mult, sp_vsbuy = {}, {}   # token -> conviction multiplier of our buy; token -> flat twin's buy USDC
    sec_of, sec_acc = {}, defaultdict(lambda: {"buys": 0, "closes": 0, "pnl": 0.0, "basis": 0.0, "wins": 0, "pp": 0.0, "bb": 0.0, "pb": 0.0})
    from . import fills as F
    if True:
        for f in F.rows():
            ts = f["time_utc"]
            if not ts:
                continue
            first = ts if first is None or ts < first else first
            last = ts if last is None or ts > last else last
            day, book, act = pt_day(ts), f["book"], f["action"]
            if book == "real":
                real_t.add(f["trader"])
            for d in (daily[(book, day)], tdaily[(book, f["trader"], day)]):
                note = f.get("note") or ""
                if "limit" in note:
                    d[9] += 1
                    if act == "BUY":
                        d[8] += 1
                if act == "SKIP":
                    d[7] += 1
                    continue
                fee = num(f["fee"])
                d[6] += fee
                if act == "BUY":
                    d[0] += 1; d[1] += num(f["usdc"])
                elif act in ("SELL", "SETTLE"):
                    pnl = num(f["pnl"])
                    basis = num(f["usdc"]) - fee - pnl   # cost (incl. buy fee) of the shares closed
                    d[2] += 1; d[3] += basis; d[4] += pnl; d[5] += 1 if pnl > 0 else 0
                    d[10] += pnl * pnl; d[11] += basis * basis; d[12] += pnl * basis
            if book in live_b and f["trader"] in live_t and ts >= since:   # bets placed under the current rules
                key = (book, f.get("token_id"))
                if act == "BUY":
                    cur_keys.add(key); cur["buys"] += 1
                elif act == "SKIP":
                    cur["skips"] += 1
                elif act in ("SELL", "SETTLE") and key in cur_keys:
                    p = num(f["pnl"]); b = num(f["usdc"]) - num(f["fee"]) - p
                    cur["closes"] += 1; cur["pnl"] += p; cur["basis"] += b; cur["wins"] += p > 0
                    cur["pp"] += p * p; cur["bb"] += b * b; cur["pb"] += p * b
            if sp and book in (sp["book"], sp["vs"]) and ts >= sp["since_utc"] and act != "SKIP":
                tok = f.get("token_id")
                if act == "BUY" and book == sp["vs"]:
                    sp_vsbuy[tok] = num(f["usdc"]); keys = []   # counted at the end, only for bets both books made
                elif act == "BUY":
                    m = re.search(r"conviction ([\d.]+)x", f.get("note") or "")
                    sp_mult[tok] = float(m.group(1)) if m else 1.0
                    keys = [book]
                elif book == sp["vs"]:
                    keys = [book] if tok in sp_mult else []
                else:
                    keys = [book] + ([("bucket", conv_bucket(sp_mult[tok])), ("trader", f["trader"])] if book == sp["book"] and tok in sp_mult else [])
                for k in keys:
                    a = sp_acc[k]
                    if act == "BUY":
                        a["buys"] += 1; a["buy_usd"] += num(f["usdc"])
                    elif act in ("SELL", "SETTLE"):
                        p_ = num(f["pnl"]); b_ = num(f["usdc"]) - num(f["fee"]) - p_
                        a["closes"] += 1; a["pnl"] += p_; a["basis"] += b_; a["wins"] += p_ > 0
                        a["pp"] += p_ * p_; a["bb"] += b_ * b_; a["pb"] += p_ * b_
            if act == "BUY":   # Dec 20: sector of each copy, from its buy (fav/dog needs the entry price)
                sec_of[(book, f.get("token_id"))] = SEC.sector_of(f["title"], f["outcome"], f["event_slug"],
                                                                  f["trader_price"], f["category"])
                sec_acc[sec_of[(book, f.get("token_id"))]]["buys"] += 1
            elif act in ("SELL", "SETTLE") and (book, f.get("token_id")) in sec_of:
                a = sec_acc[sec_of[(book, f.get("token_id"))]]
                p_ = num(f["pnl"]); b_ = num(f["usdc"]) - num(f["fee"]) - p_
                a["closes"] += 1; a["pnl"] += p_; a["basis"] += b_; a["wins"] += p_ > 0
                a["pp"] += p_ * p_; a["bb"] += b_ * b_; a["pb"] += p_ * b_
            if act in ("SELL", "SETTLE"):
                p_ = num(f["pnl"]); x = by_sport[(book, sport(f), day)]
                x[0] += 1; x[1] += num(f["usdc"]) - num(f["fee"]) - p_; x[2] += p_
            if act == "SKIP":
                skips[book][skip_reason(f.get("note"))] += 1
            elif act in ("SELL", "SETTLE"):
                pnl = num(f["pnl"]); seqs[f["trader"]][book].append((ts, pnl, num(f["usdc"]) - num(f["fee"]) - pnl))

    clv = defaultdict(lambda: [0, 0.0, 0])  # (trader, day) -> n, sum clv cents, n beat close
    p = os.path.join(C.STATE, "clv_signals.csv")
    if os.path.exists(p):
        with open(p, newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("clv_c") in (None, "") or not r.get("time_utc"):
                    continue
                if not 0.01 < num(r.get("close")) < 0.99:   # settled before the listed start: no usable close
                    continue
                c = num(r["clv_c"])
                x = clv[(r["trader"], pt_day(r["time_utc"]))]
                x[0] += 1; x[1] += c; x[2] += c > 0

    notes = book_notes()
    books = []
    for name, bk in pf["books"].items():
        cfg = C.BOOKS.get(name, {})
        pos = bk.get("positions", {})
        books.append({
            "name": name, "active": name in C.BOOKS, "live": name == "real",
            "why": REAL_WHY.get(name) or getattr(C, "LIVE_BOOKS", {}).get(name) or getattr(C, "OUT_REASONS", {}).get(name, "Not reviewed."), "mode": cfg.get("mode", "?"), "stake": cfg.get("stake"),
            "source": cfg.get("source") or ("fixed wallets" if cfg.get("wallets") else "?"),
            "note": notes.get(name, ""), "start_cash": bk["start_cash"], "cash": round(bk["cash"], 2),
            "realized": round(bk["realized_pnl"], 2), "fees": round(bk["fees"], 2),
            "open_n": len(pos), "open_cost": round(sum(x["cost"] + x["fee"] for x in pos.values()), 2),
            "pending": len(bk.get("pending") or {}),
            "skips": sorted(skips[name].items(), key=lambda kv: -kv[1])[:6],
            # Dec 20 (user): manual trades in the real account kept apart from the bot's copies
            "account": live_orders.account_split(bk) if name == "real" else None,
        })
    r2 = lambda v: round(v, 4)
    rd = lambda a: {k: r2(v) for k, v in a.items()}
    spot = None
    if sp:
        fl = sp_acc[sp["vs"]]
        for tok, u in sp_vsbuy.items():
            if tok in sp_mult: fl["buys"] += 1; fl["buy_usd"] += u
        spot = {**sp, "main": rd(sp_acc[sp["book"]]), "flat": rd(sp_acc[sp["vs"]]),
                "buckets": [{"name": n, **rd(sp_acc[("bucket", n)])} for n in CONV_BUCKETS],
                "traders": sorted(({"name": k[1], **rd(v)} for k, v in sp_acc.items() if isinstance(k, tuple) and k[0] == "trader"),
                                  key=lambda r: -r["basis"])}
    return {
        "sectors": sector_rows(sec_acc, rd), "repo": os.environ.get("GITHUB_REPOSITORY", "jmath675/polytrader"),
        "spotlight": spot, "models": model_rows(), "nfl": nfl_rows(), "cbb": cbb_rows(), "nba": nba_rows(),
        "form": trader_form(seqs), "hot": hot_weeks(),
        "strategy": {**cs, "live": {k: round(v, 4) for k, v in cur.items()},
                     "open_n": sum(1 for b in live_b for p in pf["books"].get(b, {}).get("positions", {}).values()
                                   if (p.get("opened_utc") or p.get("time_utc") or "") >= since and p.get("trader") in live_t)} if cs else None,
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "last_cycle_utc": pf.get("last_run_utc"), "created_utc": pf.get("created_utc"),
        "first_fill_utc": first, "last_fill_utc": last, "tz": "Pacific",
        "open": open_bets(pf), "books": books, "live_traders": sorted(real_t),
        "daily": [[b, d] + [r2(v) for v in vals] for (b, d), vals in sorted(daily.items())],
        "traders": [[b, t, d] + [r2(v) for v in vals] for (b, t, d), vals in sorted(tdaily.items())],
        "sports": [[*k, n, r2(b), r2(p)] for k, (n, b, p) in sorted(by_sport.items())],
        "clv": [[t, d, n, r2(s), w] for (t, d), (n, s, w) in sorted(clv.items())],
    }


def model_rows():
    """Paper picks from the CBB model and NFL rules (model_bets.py): the totals, all open picks, last 200 settled."""
    def read(name):
        p = os.path.join(C.STATE, name)
        if not os.path.exists(p):
            return []
        with open(p, newline="") as fh:
            return list(csv.DictReader(fh))
    keep = ("sport", "rule", "event_slug", "start_utc", "pick", "model_p", "price", "status", "pnl")
    bets = [{k: b[k] for k in keep} for b in read("model_bets.csv")]
    return {"summary": read("model_summary.csv"),
            "bets": [b for b in bets if b["status"] == "open"] + [b for b in bets if b["status"] != "open"][-200:]}


def nfl_rows():
    """NFL expected spreads and totals (models/nfl/predict.py), upcoming games only."""
    p = os.path.join(C.STATE, "nfl_preds.csv")
    if not os.path.exists(p):
        return []
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    with open(p, newline="") as fh:
        return [r for r in csv.DictReader(fh) if r["start_utc"] > now]


def cbb_rows():
    """College expected spreads and totals (models/cbb/predict.py), upcoming games only, in nfl_rows' column names."""
    p = os.path.join(C.STATE, "cbb_preds.csv")
    if not os.path.exists(p):
        return []
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    with open(p, newline="") as fh:
        return [{"start_utc": r["date"], "home": r["home"], "away": r["away"], "pred_margin": f'{float(r["pred_margin"]):.1f}', "pred_total": r["pred_total"],
                 "book_margin": f'{-float(r["espn_home_spread"]):g}' if r["espn_home_spread"] else "", "book_total": r["over_under"]}
                for r in csv.DictReader(fh) if r["date"] > now and r["pred_margin"]]


def nba_rows():
    """NBA expected spreads and totals (models/nba/predict.py), upcoming games only, in nfl_rows' column names."""
    p = os.path.join(C.STATE, "nba_preds.csv")
    if not os.path.exists(p):
        return []
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    with open(p, newline="") as fh:
        return [{"start_utc": r["tip"], "home": r["home"], "away": r["away"], "pred_margin": r["pred_margin"], "pred_total": r["pred_total"],
                 "book_margin": f'{-float(r["book_spread"]):g}' if r["book_spread"] else "", "book_total": r["book_total"], "home_out": r["home_out"], "away_out": r["away_out"]}
                for r in csv.DictReader(fh) if r["tip"] > now and r["pred_margin"]]


def sector_rows(paper, rd):
    """One row per sector: paper copies (all books), the backtest (backtest/sectors_results.csv) and on/off."""
    bt = {}
    p = os.path.join(C.ROOT, "backtest", "sectors_results.csv")
    if os.path.exists(p):
        with open(p, newline="") as fh:
            bt = {r["sector"]: r for r in csv.DictReader(fh)}
    off = SEC.off_set(C.STATE)
    out = []
    split = {"total": ("over", "under"), "spread": ("spread fav", "spread dog")}   # live bets always know the side
    from_bt = {f"{k.rsplit(' ', 1)[0]} {x}" if k.rsplit(" ", 1)[-1] in split else k
               for k, r in bt.items() if num(r.get("all_bets")) >= 50 for x in split.get(k.rsplit(" ", 1)[-1], (k,))}
    for s in sorted(set(paper) | from_bt | off):
        b = bt.get(s) or bt.get(SEC.coarse(s)) or {}
        out.append({"sector": s, "on": s not in off, "paper": rd(paper[s]) if s in paper else None,
                    "bt_level": b.get("sector", ""),
                    "bt": {k: (num(v) if v not in ("", None) else None) for k, v in b.items() if k != "sector"}})
    return out


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(C.ROOT, "dashboard", "index.html")
    data = build()
    tpl = open(os.path.join(HERE, "dashboard_template.html")).read()
    html = tpl.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w") as fh:
        fh.write(html)
    print(f"dashboard: {out} ({len(html) / 1e3:.0f} KB, {len(data['daily'])} book-days, "
          f"{len(data['traders'])} trader-days, {len(data['clv'])} clv-days)")


if __name__ == "__main__":
    main()
