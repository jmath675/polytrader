"""Real Polymarket US prices for scoring copy trades (Dec 14, user: "use US prices").

For an international entry we find the same bet on Polymarket US (same event slug; moneyline, spread or total at the
same line), read the US ask 30s after the trader's fill from the public minute price history, and copy only when that
ask is at or below the trader's price (the live US price gate). Return is after the US API taker fee, no rebate.
Ported from losing_markets/us_real/match.py + us_px.py (Dec 10 backtest)."""
import bisect, json, re, threading
from shared import api
from . import config as C
from . import scout as S

US_PH = "https://gateway.polymarket.us/v1/price-history"
_EV, _US, _L = {}, {}, threading.Lock()   # _US: international event slug -> its US slug when that differs
norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def us_event(slug):
    """[{slug, sides:[{description, long, team:[names]}]}] for a US event, or None if not listed."""
    with _L:
        if slug in _EV: return _EV[slug]
    for us_slug in (p + s for s in api.us_slugs(slug) for p in ("", "aec-")):  # events before ~spring 2026 carry an "aec-" prefix
        d = S.get(S.US_GW, {"slug": us_slug})
        x = (d or {}).get("events") or []
        if x and x[0].get("slug") == us_slug: break
    out = None
    if x and x[0].get("slug") == us_slug:
        def side(s):
            t = s.get("team") or {}
            return {"description": s.get("description"), "long": s.get("long"),
                    "team": [t.get(k) for k in ("name", "alias", "safeName", "abbreviation", "displayAbbreviation") if t.get(k)]}
        out = [{"slug": m.get("slug"), "sides": [side(s) for s in m.get("marketSides") or []]} for m in x[0].get("markets") or []]
    with _L:
        if out is not None: _US[slug] = us_slug.removeprefix("aec-")
        _EV[slug] = out
    return out


def _team_hit(o, side):
    o = norm(o)
    names = [norm(x) for x in side["team"] + [side["description"] or ""] if x]
    return any(n and (n == o or (len(n) > 2 and (f" {n} " in f" {o} " or f" {o} " in f" {n} "))) for n in names)


def _period(rest):
    m = re.search(r"(?:^|-)(1h|2h|fh|sh|1q|2q|3q|4q|p1|p2|p3|f5)(?:-|$)", rest)
    return {"fh": "1h", "sh": "2h"}.get(m.group(1), m.group(1)) if m else ""


def match(e, m):
    """(us_slug, 'long'|'short') for entry e (event_slug, token_id) in gamma market m (slug, question, outcomes,
    clob_token_ids), or (None, reason)."""
    ev = e.get("event_slug")
    ms = us_event(ev) if ev else None
    if not m or not ms: return None, "no_us_event"
    try:
        outs, toks = json.loads(m["outcomes"]), json.loads(m["clob_token_ids"])
        o = outs[toks.index(e["token_id"])]
    except Exception:
        return None, "token"
    slug = m.get("slug") or ""
    rest = slug[len(ev):].lstrip("-") if slug.startswith(ev) else slug
    if slug.startswith(ev):   # from here on, use the US site's event slug and team codes
        ev = _US.get(ev, ev)
        code = api.TEAM_ALIASES.get(ev.split("-")[0], {}).get(rest, rest)
        slug = f"{ev}-{code}" if rest else ev
    bym = {x["slug"]: x for x in ms}

    def side_of(x, want=None):
        if o in ("Yes", "No"): return "long" if o == "Yes" else "short"
        for s in x["sides"]:
            if o in ("Over", "Under"):
                if (s["description"] or "").lower() == o.lower(): return "long" if s["long"] else "short"
            elif _team_hit(o, s) and (want is None or (s["description"] or "").replace("+", "") == want.replace("+", "")):
                return "long" if s["long"] else "short"
        return None
    for cand in ("atc-" + slug, "aec-" + slug) + (("aec-" + ev,) if rest in ("", "moneyline") else ()):
        if cand in bym:
            sd = side_of(bym[cand])
            if sd: return cand, sd
    per = _period(rest)
    tm = re.search(r"total-(\d+)pt(\d+)$", rest)
    if tm and "games" not in rest and "round" not in rest and "kill" not in rest:
        L = f"{tm.group(1)}pt{tm.group(2)}"
        for x in ms:
            if not (x["slug"] or "").startswith("tsc-" + ev): continue
            xr = x["slug"][len("tsc-" + ev):].lstrip("-")
            if _period(xr) == per and re.search(r"(?:^|-)" + L + "$", xr) and not re.search(r"team|(^|-)tt-|-(home|away)-", xr):
                sd = side_of(x)
                if sd: return x["slug"], sd
        return None, "total_line_not_on_us"
    sm = re.search(r"spread-(home|away)-(\d+)pt(\d+)$", rest)
    if sm:
        L = float(f"{sm.group(2)}.{sm.group(3)}")
        fav = re.search(r"Spread:\s*(.*?)\s*\(-", m.get("question") or "")
        if not fav: return None, "spread_parse"
        fav = fav.group(1)
        is_fav = norm(o) == norm(fav) or norm(fav) in norm(o) or norm(o) in norm(fav)
        want = f"{'-' if is_fav else '+'}{L:.2f}"
        for x in ms:
            if not (x["slug"] or "").startswith("asc-"): continue
            xr = x["slug"][len("asc-" + ev):].lstrip("-")
            if _period(xr) != per: continue
            sd = side_of(x, want)
            if sd: return x["slug"], sd
        return None, "spread_line_not_on_us"
    return None, "other_type"


def us_ask(us_slug, side, t):
    """Best ask of our side on Polymarket US at time t (minute display prices), or None."""
    a = int(t) // 600 * 600 - 600  # 20-minute windows on a 10-minute grid, so nearby entries share a cached request
    d = S.get(US_PH, {"symbol": us_slug, "timestamp.startTimestamp": a, "timestamp.endTimestamp": a + 1800, "fidelity": 1})
    h = (d or {}).get("history") or []
    if not h: return None
    ts = [p["timestamp"] for p in h]
    i = bisect.bisect_right(ts, t) - 1
    if i < 0: return None   # only later quotes: using one would peek ahead
    p = h[i]
    v = p.get("longPrice" if side == "long" else "shortPrice")
    return float(v) if v is not None and 0.01 < float(v) < 0.99 else None


def real_copy_us(e, m, delay=None):
    """(filled, return) on real US prices: None = no US market/price, False = gate skipped, True = copied.
    Needs e['payout']."""
    us_slug, side = match(e, m)
    if not us_slug: return None, None
    ask = us_ask(us_slug, side, int(e["timestamp"]) + (delay or S.COPY_DELAY_S))
    if ask is None: return None, None
    if not -1e-9 <= e["price"] - ask <= 0.05 + 1e-9: return False, None   # 5c+ under their price: an empty book, not a real ask (backtest gate)
    return True, e["payout"] / (ask + C.US_TAKER_FEE * ask * (1 - ask)) - 1


def clv(ask, close, close_other):
    """Cents the closing mid is above our ask; None without a usable close (books 6c+ wide are left out)."""
    if None in (ask, close, close_other) or close + close_other >= 1.06: return None
    return round(((close + 1 - close_other) / 2 - ask) * 100, 2)


def close_gain(e, m, delay=None):
    """(clv or None, fee) in cents for an entry real_copy_us copied: our ask against the mid 2 min before the start."""
    us_slug, side = match(e, m)
    ask, t = us_ask(us_slug, side, int(e["timestamp"]) + (delay or S.COPY_DELAY_S)), int(S.ts_of(m["game_start"])) - 120
    if ask is None: return None, C.US_TAKER_FEE * e["price"] * (1 - e["price"]) * 100   # price fetch failed the second time
    other = "short" if side == "long" else "long"
    return clv(ask, us_ask(us_slug, side, t), us_ask(us_slug, other, t)), C.US_TAKER_FEE * ask * (1 - ask) * 100
