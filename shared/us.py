"""Match an international Polymarket event, market and side to Polymarket US. The live bot's real orders use this."""
import json
import os
import re
import time

from . import api

_us_cache = {}
_us_pick = {}  # (event_slug, market_slug, outcome) -> (US market slug, our side is YES), for real orders


def _tokens(s):
    return set(t for t in re.split(r"[^a-z0-9]+", (s or "").lower()) if t)


_GAME = re.compile(r"^([a-z0-9]+)-([a-z0-9]+)-([a-z0-9]+)-(\d{4}-\d\d-\d\d)$")
_US_INDEX = None


def _us_index():
    """league -> date -> [US game slugs] for open US events, cached 20 min on the runner (not committed)."""
    global _US_INDEX
    if _US_INDEX is not None:
        return _US_INDEX
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "polytrader_us_index.json")
    try:
        if time.time() - os.path.getmtime(path) < 1200:
            _US_INDEX = json.load(open(path))
            return _US_INDEX
    except (OSError, ValueError):
        pass
    idx = {}
    for off in range(0, 10000, 500):
        try:
            evs = api.get(f"{api.US}/events", {"limit": 500, "offset": off, "active": "true", "closed": "false"},
                          tries=2).get("events") or []
        except Exception:
            break
        for e in evs:
            m = _GAME.match(e.get("slug") or "")
            if m:
                idx.setdefault(m[1], {}).setdefault(m[4], []).append(e["slug"])
        if len(evs) < 500:
            break
    _US_INDEX = idx
    try:
        json.dump(idx, open(path, "w"))
    except OSError:
        pass
    return idx


def _same_team(lg, intl, us):
    return intl == us or api.TEAM_ALIASES.get(lg, {}).get(intl) == us or \
        (min(len(intl), len(us)) >= 2 and (intl.startswith(us) or us.startswith(intl)))


def us_event_for(event_slug):
    """The US event for an international event slug: same slug, else same league/date with matching team codes."""
    ev = api.us_event(event_slug)
    if ev:
        return ev
    m = _GAME.match(event_slug or "")
    if not m:
        return None
    lg, a, b, day = m[1], m[2], m[3], m[4]
    for d in api.us_days(lg, day):
        for us_slug in _us_index().get(lg, {}).get(d, []):
            u = _GAME.match(us_slug)
            if _same_team(lg, a, u[2]) and _same_team(lg, b, u[3]):
                return api.us_event(us_slug)
    return None


def _side_is(side, outcome):
    """Does this US market side belong to the trader's outcome? Checks the side label and its team's names."""
    o = (outcome or "").lower().strip()
    if not o:
        return False
    team = side.get("team") or {}
    for n in (side.get("description"), team.get("name"), team.get("alias"), team.get("abbreviation")):
        n = (n or "").lower().strip()
        if len(n) >= 2 and (n == o or (len(n) >= 4 and (n in o or o in n))):
            return True
    return False


def _spread_pick(ev, market_slug, outcome):
    """Intl "...-spread-home-4pt5" = home team -4.5 (outcomes [named team, other]). Find the US full-game (or first
    half) spread market and side for the trader's team at the same line. Returns (market, side) or (None, None)."""
    m = re.search(r"-(1h-)?spread-(home|away)-(\d+)pt(\d)$", market_slug or "")
    if not m:
        return None, None
    x = float(f"{m[3]}.{m[4]}")
    g = _GAME.match(ev.get("slug") or "")
    if not g:
        return None, None
    named = g[3] if m[2] == "home" else g[2]   # US code of the team laid at -x
    want_type = "first_half_spread" if m[1] else "full_game_spread"
    for mk in ev.get("markets") or []:
        if want_type not in (mk.get("sportsMarketType") or ""):
            continue
        for sd in mk.get("marketSides") or []:
            if not _side_is(sd, outcome):
                continue
            line = -x if _same_team(g[1], (sd.get("team") or {}).get("abbreviation") or "", named) else x
            try:
                if abs(float(sd.get("description")) - line) < 1e-6:
                    return mk, sd
            except (TypeError, ValueError):
                pass
    return None, None


def us_match(event_slug, market_slug, outcome):
    """Find the same event on Polymarket US and the closest market. Returns (listed, market question, price)."""
    if event_slug not in _us_cache:
        _us_cache[event_slug] = us_event_for(event_slug)
    ev = _us_cache[event_slug]
    if not ev:
        return False, "", ""
    if re.search(r"team-total|-([1-4]q|2h)-(spread|total)-|-([1-4]q|[12]h)-moneyline", market_slug or ""):
        return True, "(event listed, market not matched)", ""  # team totals, quarters, halves' winners: no reliable US mapping yet
    best, side = _spread_pick(ev, market_slug, outcome)
    if best is None and re.search(r"-spread-(home|away)-", market_slug or ""):   # a near match could be the other side of the line
        return True, "(event listed, market not matched)", ""
    t = re.search(r"-(1h-)?total-(\d+)pt(\d)$", market_slug or "")
    if best is None and t:  # game total: same line in the full-game (or first-half) total market
        x, typ = float(f"{t[2]}.{t[3]}"), ("first_half_total" if t[1] else "full_game_total")
        best = next((m for m in ev.get("markets") or [] if typ in (m.get("sportsMarketType") or "")
                     and m.get("line") is not None and abs(float(m["line"]) - x) < 1e-6), None)
        if best is None:
            return True, "(event listed, market not matched)", ""
    if best is None and (market_slug or "") == (event_slug or ""):  # moneyline: the full-game winner market
        best = next((m for m in ev.get("markets") or [] if m.get("slug") == "aec-" + ev.get("slug", "")
                     or (m.get("sportsMarketType") or "").endswith(("full_game_winner", "match_winner"))), None)
    if best is None:
        want = _tokens((market_slug or "").replace(event_slug or "", ""))
        nums = {t for t in want if any(ch.isdigit() for ch in t) and "pt" in t}
        best_score = 0.0
        for m in ev.get("markets") or []:
            have = _tokens(m.get("slug", "").replace(ev.get("slug", ""), ""))
            if nums and not nums <= have:
                continue
            score = len(want & have) / max(len(want | have), 1)
            if score > best_score:
                best, best_score = m, score
        if not best:
            return True, "(event listed, market not matched)", ""
    price = ""
    bid = (best.get("bestBidQuote") or {}).get("value")
    ask = (best.get("bestAskQuote") or {}).get("value")
    if side is None:
        side = next((sd for sd in best.get("marketSides") or [] if _side_is(sd, outcome)), None)
    if side is not None:
        _us_pick[(event_slug, market_slug, outcome)] = (best.get("slug"), side.get("long", True))
        if side.get("long", True) and ask:
            price = ask
        elif not side.get("long", True) and bid:
            price = f"{1 - float(bid):.3f}"
    return True, best.get("question", "")[:120], price
