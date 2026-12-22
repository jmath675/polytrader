"""Expert picks book (Dec 4, user): Sharp or Square podcast picks, paper-bet on Polymarket US spreads.
Dec 14 (user): also The Favorites podcast's five DraftKings-contest plays (parse_favorites, state/podcasts/favorites/).

tools/podcast.py transcribes the Thursday "SHARP ... Bets" and Sunday "FINAL ... Bets" shows into
state/podcasts/<date>.txt. This module pulls the picks out by keywords (no AI, no API cost):
  - Thursday: the "Sharp versus Square" segment near the end (one pick per host)
  - Sunday: the "final five" recap ("Here's our final five...", "to reiterate, we did ...")
Each pick (team + spread) is matched to the same line on Polymarket US (it lists every half-point alt
spread), bought at the US ask when the run sees it, its last pre-game price kept as the close (CLV),
and graded from the market's settlement. Rows: state/experts.csv. Picks whose game had started before
we saw them are graded for the record only (no bet).
"""
import csv, datetime as dt, functools, glob, json, os, re, time

from shared import api
from . import config as C

STAKE = 10.0
PATH = os.path.join(C.STATE, "experts.csv")
FIELDS = ["episode", "show", "kind", "team", "line", "quote", "event_slug", "market_slug", "side", "game_start",
          "seen_utc", "status", "entry", "close", "clv_c", "result", "pnl"]

TEAMS = {
    "ari": ["cardinals", "arizona"], "atl": ["falcons", "atlanta"], "bal": ["ravens", "baltimore"],
    "buf": ["bills", "buffalo"], "car": ["panthers", "carolina"], "chi": ["bears", "chicago"],
    "cin": ["bengals", "bangles", "cincinnati"], "cle": ["browns", "cleveland"], "dal": ["cowboys", "dallas"],
    "den": ["broncos", "denver"], "det": ["lions", "detroit"], "gb": ["packers", "green bay"],
    "hou": ["texans", "houston"], "ind": ["colts", "indianapolis", "indy", "indie"],
    "jax": ["jaguars", "jags", "jacksonville"], "kc": ["chiefs", "kansas city"],
    "lv": ["raiders", "las vegas"], "lac": ["chargers"], "lar": ["rams"], "mia": ["dolphins", "miami"],
    "min": ["vikings", "minnesota"], "ne": ["patriots", "pats", "new england"], "no": ["saints", "new orleans"],
    "nyg": ["giants", "new york football giants"], "nyj": ["jets"], "phi": ["eagles", "philadelphia", "philly"],
    "pit": ["steelers", "pittsburgh"], "sf": ["49ers", "niners", "forty niners", "san francisco"],
    "sea": ["seahawks", "seattle"], "tb": ["buccaneers", "bucs", "bucks", "tampa bay", "tampa"],
    "ten": ["titans", "tennessee"], "was": ["commanders", "washington"],
}
_NAME = sorted(((n, a) for a, ns in TEAMS.items() for n in ns), key=lambda x: -len(x[0]))
_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
_NUM = r"(\d+(?:\.5)?|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + r")"
_PICK = re.compile(r"\b(" + "|".join(re.escape(n) for n, _ in _NAME) + r")\b[^.]{0,25}?\b(plus|minus|\+|-)\s*"
                   + _NUM + r"(\s+and\s+a\s+half)?", re.I)


def _num(tok, half):
    v = float(tok) if tok[0].isdigit() else float(_WORDS[tok.lower()])
    return v + (0.5 if half else 0.0)


def parse(path):
    """[(kind, team_abbr, line, quote)] from one transcript."""
    lines = open(path).read().splitlines()
    title = lines[0].lower() if lines else ""
    body = [re.sub(r"^\[\s*\d+:\d\d\]\s*", "", l) for l in lines[2:]]
    if "final" in title:
        kind, anchor, span = "official_five", re.compile(r"final five|reiterate|picks? (are )?(in|confirmed)", re.I), 45
    else:
        kind, anchor, span = "sharp_vs_square", re.compile(r"sharp (versus|vs\.?|or) square\. we", re.I), 12
    hits = [i for i, l in enumerate(body) if anchor.search(l)]
    if kind == "sharp_vs_square":  # Dec 10: picks are said as "I'm going with / taking / I'll go X", often without a line
        return _svs(body)
    if not hits:
        return []
    if kind == "official_five":  # the recap is the last anchor that has picks right after it
        hits = [i for i in hits if i > len(body) // 3]
    out = []
    for i in reversed(hits):
        text = " ".join(body[i:i + span])
        text = re.sub(r"[.,!?]", " ", text)  # "we did Seattle. Minus one and a half."
        found, seen = [], set()
        for m in _PICK.finditer(text):
            abbr = dict(_NAME)[m.group(1).lower()]
            if abbr in seen: continue
            seen.add(abbr)
            sign = -1 if m.group(2).lower() in ("minus", "-") else 1
            found.append((kind, abbr, sign * _num(m.group(3), m.group(4)), m.group(0)))
        want = 5 if kind == "official_five" else 2
        if len(found) >= want:
            out = found[:want]
            break
        out = out or found
    return out


_TEAMRX = "(" + "|".join(re.escape(n) for n, _ in _NAME) + ")"
_CALL = re.compile(r"\b(?:i'?m (?:going|gonna go|gonna take|taking|on)|i'?ll (?:go|take|do)|give me|going with)"
                   r"(?: (?:with|into|to|in on|on))?(?: the)?(?: new york| los angeles| las vegas)?(?: football)? " + _TEAMRX + r"\b"
                   r"(?:[^.]{0,20}?\b(plus|minus)\s*" + _NUM + r"(\s+and\s+a\s+half)?)?", re.I)


def _svs(body):
    """Thursday Sharp vs Square: the last 'sharp versus square' segment; each host's call is the first team named
    after 'I'm going with / I'm taking / I'll go / give me'. Line is None when not said (main line used)."""
    idx = [i for i, l in enumerate(body) if re.search(r"sharp (versus|vs\.?|or) square", l, re.I) and i > len(body) * 0.5]
    if not idx: return []
    text = re.sub(r"[,!?]", " ", " ".join(body[idx[-1]:idx[-1] + 45]))
    text = re.split(r"that'?s our show|that is our show|survivor", text, flags=re.I)[0]
    out, seen = [], set()
    for m in _CALL.finditer(text):
        abbr = dict(_NAME)[m.group(1).lower()]
        if abbr in seen: continue
        seen.add(abbr)
        line = None
        if m.group(2):
            line = (-1 if m.group(2).lower() == "minus" else 1) * _num(m.group(3), m.group(4))
        out.append(("sharp_vs_square", abbr, line, m.group(0)))
    return out[:2]


_FAV_END = re.compile(r"draft ?kings sports app|code favorites|favorites will return", re.I)
_FAV_START = re.compile(r"finali[sz]e|final five|run through it|sounds like five", re.I)


def parse_favorites(path):
    """The Favorites (Dec 14, user): the closing recap of the five DraftKings-contest plays. Each team named there
    takes the first "plus/minus N" before the next team; opponents ("against the Chiefs") are skipped; a team named
    without a line takes the last line said for it in the ~60 lines before."""
    body = [re.sub(r"^\[\s*\d+:\d\d\]\s*", "", l) for l in open(path).read().splitlines()[2:]]
    end = next((i for i in range(len(body) - 1, -1, -1) if _FAV_END.search(body[i])), len(body) - 1)
    start = next((i for i in range(end, max(-1, end - 15), -1) if _FAV_START.search(body[i])), max(0, end - 6))
    clean = lambda t: re.sub(r"[.,!?]", " ", t)
    text, before = clean(" ".join(body[start:end + 1])), clean(" ".join(body[max(0, start - 60):start]))
    teams = list(re.finditer(r"\b" + _TEAMRX + r"\b", text, re.I))
    out, seen, opp = [], set(), set()
    for k, m in enumerate(teams):
        abbr = dict(_NAME)[m.group(1).lower()]
        if re.search(r"\b(against|versus|vs|rival|her|his)\s+(the\s+)?$", text[:m.start()], re.I):
            opp.add(abbr)  # "against the Eagles", "rival Cincinnati Bengals": the opponent, not a pick
        if abbr in seen or abbr in opp:
            continue
        seg = text[m.end():teams[k + 1].start() if k + 1 < len(teams) else len(text)]
        n = re.search(r"\b(plus|minus)\s*" + _NUM + r"(\s+and\s+a\s+half)?", seg, re.I)
        if n:
            line, quote = (-1 if n.group(1).lower() == "minus" else 1) * _num(n.group(2), n.group(3)), m.group(0) + seg[:n.end()]
        else:
            prev = [x for x in _PICK.finditer(before) if dict(_NAME)[x.group(1).lower()] == abbr]
            if not prev: continue
            x = prev[-1]
            line, quote = (-1 if x.group(2).lower() in ("minus", "-") else 1) * _num(x.group(3), x.group(4)), x.group(0)
        seen.add(abbr)
        out.append(("favorites_five", abbr, line, " ".join(quote.split())))
    return out[:5]


@functools.lru_cache(maxsize=None)
def _events(since, until):
    a = dt.datetime.fromtimestamp(since, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    b = dt.datetime.fromtimestamp(until, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out, off = [], 0
    while off < 6000:
        d = api.get(f"{api.US}/events", {"limit": 100, "offset": off, "endDateMin": a, "endDateMax": b}) or {}
        evs = d.get("events") or []
        out += [e["slug"] for e in evs if re.match(r"nfl-[a-z]+-[a-z]+-\d{4}-\d\d-\d\d$", e.get("slug", ""))]
        if len(evs) < 100: break
        off += 100
    return out


def _quote(m, side):
    bid = float((m.get("bestBidQuote") or {}).get("value") or 0)
    ask = float((m.get("bestAskQuote") or {}).get("value") or 0)
    return (ask or None) if side == "long" else ((1 - bid) if bid else None)


def match(abbr, line, ep_ts):
    """(event, market, side) on Polymarket US for team abbr at spread line, game within 8 days of the episode."""
    for slug in _events(ep_ts, ep_ts + 8 * 86400):
        a, b = slug.split("-")[1:3]
        if abbr not in (a, b): continue
        ev = api.us_event(slug)
        if line is None:  # no line said: take the main line (this team's spread priced closest to 50c)
            best = None
            for m in (ev or {}).get("markets") or []:
                if m.get("sportsMarketType") != "football_team_full_game_spread": continue
                lt = next(((x.get("team") or {}).get("abbreviation") for x in m.get("marketSides") or [] if x.get("long")), None)
                side = "long" if lt == abbr else "short"
                q = _quote(m, side)
                if q and (best is None or abs(q - 0.5) < best[0]): best = (abs(q - 0.5), m, side)
            return (ev, best[1], best[2]) if best else (ev, None, None)
        for m in (ev or {}).get("markets") or []:
            if m.get("sportsMarketType") != "football_team_full_game_spread": continue
            sides = m.get("marketSides") or []
            long_team = next(((s.get("team") or {}).get("abbreviation") for s in sides if s.get("long")), None)
            ln = float(m.get("line") or 0)
            if long_team == abbr and abs(ln - line) < 1e-6:
                return ev, m, "long"
            if long_team and long_team != abbr and abs(ln + line) < 1e-6:
                return ev, m, "short"
        return ev, None, None
    return None, None, None


def _load():
    if not os.path.exists(PATH): return []
    with open(PATH) as f: return list(csv.DictReader(f))


def _save(rows):
    with open(PATH, "w", newline="") as f:
        w = csv.DictWriter(f, FIELDS); w.writeheader(); w.writerows(rows)


def _who(kind):
    return "The Favorites (top 5)" if kind == "favorites_five" else f"Sharp or Square ({kind.replace('_', ' ')})"


def _fill(r, action, pnl="", when=None):
    """Mirror a pick into the fills log (state/fills/) as book "experts" so it shows with the trader books (Dec 11, user)."""
    from .run import log_fill
    e = float(r["entry"] or 0)
    per = e + C.US_TAKER_FEE * e * (1 - e)
    shares = STAKE / per if per else 0
    log_fill({"time_utc": when or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"), "book": "experts", "action": action,
              "trader": _who(r["kind"]), "title": r["event_slug"],
              "outcome": f"{r['team'].upper()} {float(r['line']):+g}", "category": "Sports", "trader_price": r["entry"],
              "our_price": r["entry"], "shares": f"{shares:.4f}", "usdc": f"{shares * e:.4f}",
              "fee": f"{shares * (per - e):.4f}", "pnl": pnl, "note": r["quote"][:80], "us_listed": "True",
              "us_market": r["market_slug"], "us_price": r["entry"], "event_slug": r["event_slug"],
              "market_slug": r["market_slug"], "condition_id": "", "token_id": r["market_slug"] + ":" + r["side"], "tx": ""})


def sync_book(pf, rows=None):
    """Rebuild the "experts" book in portfolio.json from experts.csv (paper, $10 per pick, $10k start)."""
    rows = rows if rows is not None else _load()
    bk = {"cash": 10_000.0, "start_cash": 10_000.0, "fees": 0.0, "realized_pnl": 0.0, "pending": {}, "positions": {}}
    for r in rows:
        if r["status"] not in ("open", "settled") or not r["entry"]: continue
        e = float(r["entry"]); per = e + C.US_TAKER_FEE * e * (1 - e); sh = STAKE / per
        bk["fees"] += sh * (per - e)
        if r["status"] == "settled":
            bk["realized_pnl"] += float(r["pnl"] or 0); bk["cash"] += float(r["pnl"] or 0)
        else:
            bk["cash"] -= STAKE
            bk["positions"][f"{r['market_slug']}:{r['side']}"] = {
                "category": "Sports", "condition_id": "", "cost": sh * e, "fee": sh * (per - e), "event_slug": r["event_slug"],
                "opened_utc": r["seen_utc"], "outcome": f"{r['team'].upper()} {float(r['line']):+g}", "shares": sh,
                "title": r["event_slug"], "token_id": "", "trader": _who(r["kind"]).split(" (")[0], "trader_price": e, "wallet": ""}
    pf["books"]["experts"] = bk


def update(log=print):
    rows = _load()
    have = {(r["episode"], r["kind"] == "favorites_five", r["team"]) for r in rows}
    now = time.time()
    src = [(p, parse) for p in sorted(glob.glob(os.path.join(C.STATE, "podcasts", "*.txt")))] + \
          [(p, parse_favorites) for p in sorted(glob.glob(os.path.join(C.STATE, "podcasts", "favorites", "*.txt")))]
    for p, parser in src:
        ep = os.path.basename(p)[:-4]
        head = open(p).readline().strip("# \n")
        ep_ts = dt.datetime.strptime(ep, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()
        for kind, abbr, line, quote in parser(p):
            if (ep, kind == "favorites_five", abbr) in have: continue
            ev, m, side = match(abbr, line, ep_ts)
            if line is None and m:  # main line taken because no line was said
                line = float(m.get("line") or 0) * (1 if side == "long" else -1)
            line = line if line is not None else 0.0
            gs = (m or {}).get("gameStartTime") or (ev or {}).get("startTime") or ""
            started = bool(gs) and dt.datetime.fromisoformat(gs.replace("Z", "+00:00")).timestamp() <= now
            px = _quote(m, side) if m and not started else None
            rows.append({"episode": ep, "show": head[:80], "kind": kind, "team": abbr, "line": line, "quote": quote,
                         "event_slug": (ev or {}).get("slug", ""), "market_slug": (m or {}).get("slug", ""),
                         "side": side or "", "game_start": gs, "seen_utc": dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M"),
                         "status": "no market" if not m else ("record only" if started or not px else "open"),
                         "entry": f"{px:.3f}" if px else "", "close": "", "clv_c": "", "result": "", "pnl": ""})
            have.add((ep, kind == "favorites_five", abbr))
            if rows[-1]["status"] == "open":
                _fill(rows[-1], "BUY")
            log(f"experts: {ep} {kind} {abbr} {line:+} -> {rows[-1]['market_slug'] or 'no US market'} {rows[-1]['status']} {rows[-1]['entry']}")
    for r in rows:  # closes and settlement
        if r["result"] or not r["market_slug"]: continue
        ev = api.us_event(r["event_slug"])
        m = next((x for x in (ev or {}).get("markets") or [] if x.get("slug") == r["market_slug"]), None)
        if not m: continue
        gs = dt.datetime.fromisoformat(r["game_start"].replace("Z", "+00:00")).timestamp() if r["game_start"] else 0
        if now < gs:
            q = _quote(m, r["side"])
            if q: r["close"] = f"{q:.3f}"
            if r["entry"] and r["close"]:
                r["clv_c"] = f"{100 * (float(r['close']) - float(r['entry'])):.1f}"
        if m.get("closed") and m.get("outcomePrices"):
            yes = float(json.loads(m["outcomePrices"])[0])
            pay = yes if r["side"] == "long" else 1 - yes
            r["result"] = "win" if pay > 0.5 else ("loss" if pay < 0.5 else "push")
            if r["status"] == "open" and r["entry"]:
                e = float(r["entry"])
                cost = e + C.US_TAKER_FEE * e * (1 - e)
                r["pnl"] = f"{STAKE * (pay / cost - 1):.2f}"
                r["status"] = "settled"
                _fill(r, "SETTLE", r["pnl"])
    _save(rows)
    return rows


if __name__ == "__main__":
    for r in update():
        print(r["episode"], r["kind"], r["team"], r["line"], r["status"], r["entry"], r["close"], r["result"], r["pnl"])
