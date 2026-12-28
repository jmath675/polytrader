"""Thin wrappers around the public Polymarket endpoints we use (no keys needed)."""
import datetime as dt
import itertools
import json
import re
import time

import requests

DATA = "https://data-api.polymarket.com/v2"
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
US = "https://gateway.polymarket.us/v1"

_S = requests.Session()
_S.headers["User-Agent"] = "polytrader-sandbox/0.1"


def get(url, params=None, tries=5):
    for i in range(tries):
        try:
            r = _S.get(url, params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** i)
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException as e:
            bad = e.response is not None and 400 <= e.response.status_code < 500   # a bad request stays bad: don't wait 15s on it
            if bad or i == tries - 1:
                raise
            time.sleep(2 ** i)
    raise RuntimeError(f"GET failed: {url} {params}")


def paged(path, params, stop=None, max_rows=50000):
    """Cursor pagination on data-api v2. stop(row) -> True ends early."""
    rows, cursor = [], None
    while True:
        p = dict(params)
        if cursor:
            p["cursor"] = cursor
        d = get(f"{DATA}/{path}", p)
        batch = d.get("data", [])
        for r in batch:
            if stop and stop(r):
                return rows
            rows.append(r)
        pg = d.get("pagination", {})
        if not pg.get("has_more") or not batch or len(rows) >= max_rows:
            return rows
        cursor = pg.get("next_cursor")


# ---- data-api ---------------------------------------------------------------
def leaderboard(period, limit=300, category="overall"):
    return paged("leaderboard", {"time_period": period, "category": category, "limit": min(limit, 500)},
                 max_rows=limit)


def activity_since(wallet, since_ts, max_rows=5000):
    """Trades by wallet newer than since_ts, oldest first."""
    rows = paged("activity", {"user": wallet, "limit": 500},
                 stop=lambda r: r["timestamp"] <= since_ts, max_rows=max_rows)
    return [r for r in reversed(rows) if r.get("type") == "TRADE"]


_TAKER = {}  # wallet -> (fetched_ts, set of tx hashes, rows)


TAKER_LAG_S = 600  # Dec 10: a taken trade shows up in /v2/trades 1-5 min after /activity; wait up to 10 min


_QUICK = {}  # transaction -> answer, so several books ask once per cycle


def quick_taker(wallet, tx, condition_id, tries=5):
    """is_taker_fill within seconds: with taker_only=false the feed is 2-3s behind, not 5 min, and lists every fill of a transaction, the
    taker first (Dec 28: 12,317 of 12,317 on 24 game markets). None = not there yet or only half of it is."""
    if (wallet, tx) in _QUICK:
        return _QUICK[wallet, tx]
    _QUICK[wallet, tx] = None
    for i in range(tries):
        rows = [r for r in get(f"{DATA}/trades", {"condition": condition_id, "limit": 500, "taker_only": "false"}).get("data", [])
                if r.get("transaction_hash") == tx]
        if len(rows) > 1:
            _QUICK[wallet, tx] = rows[0]["proxy_wallet"].lower() == wallet.lower()
            break
        if i < tries - 1:
            time.sleep(1)
    return _QUICK[wallet, tx]


def is_taker_fill(wallet, tx, trade_ts):
    """True if this fill was a trade the wallet took itself (it crossed the spread), False if someone hit the
    wallet's resting order. data-api /v2/trades defaults to takerOnly=true, so a taker fill's tx shows up there;
    /activity (what the books copy) has both. Dec 10: copies of resting-order fills lost money in every book.
    Returns None while the trade is too new to judge (the caller re-checks it next cycle)."""
    w = wallet.lower()
    got, txs, _ = _TAKER.get(w, (0, set(), []))
    if tx in txs:
        return True
    if time.time() - got > 20:  # refetch at most every 20s per wallet
        rows = get(f"{DATA}/trades", {"user": wallet, "limit": 500}).get("data", [])
        got, txs = time.time(), {r.get("transaction_hash") for r in rows}
        _TAKER[w] = (got, txs, rows)
        if tx in txs:
            return True
    return False if got >= trade_ts + TAKER_LAG_S else None


def taker_rows(wallet):
    """The wallet's latest taker trades as last fetched by is_taker_fill (conviction sizing reads their sizes)."""
    return _TAKER.get(wallet.lower(), (0, set(), []))[2]


def market_trades_since(condition_id, since_ts, max_rows=5000):
    """All fills on a market newer than since_ts (newest first)."""
    return paged("trades", {"condition": condition_id, "limit": 1000},
                 stop=lambda r: r["timestamp"] <= since_ts, max_rows=max_rows)


def holds_other_side(wallet, condition_id, token_id):
    d = get(f"{DATA}/positions", {"user": wallet, "condition": condition_id})
    return any(str(p["token_id"]) != str(token_id) and float(p.get("current_size") or 0) > 0
               for p in d.get("data", []))


def position_size(wallet, condition_id, token_id):
    d = get(f"{DATA}/positions", {"user": wallet, "condition": condition_id})
    for p in d.get("data", []):
        if str(p["token_id"]) == str(token_id):
            return float(p.get("current_size") or 0)
    return 0.0


# ---- gamma (market metadata, fees, resolution) ----------------------------
def market_by_condition(condition_id):
    d = get(f"{GAMMA}/markets", {"condition_ids": condition_id})
    if not d:  # gamma hides closed markets unless asked
        d = get(f"{GAMMA}/markets", {"condition_ids": condition_id, "closed": "true"})
    return d[0] if d else None


def closed_markets_by_conditions(condition_ids):
    """Only returns the markets among condition_ids that have closed."""
    params = [("condition_ids", c) for c in condition_ids] + [("closed", "true"), ("limit", 100)]
    return get(f"{GAMMA}/markets", params)


def event_tags(event_slug):
    d = get(f"{GAMMA}/events", {"slug": event_slug})
    if not d:
        return []
    return [t.get("label", "") for t in (d[0].get("tags") or [])]


def fee_rate(market):
    if not market or not market.get("feesEnabled"):
        return 0.0
    fs = market.get("feeSchedule") or {}
    return float(fs.get("rate") or 0.0)


def outcome_prices(market):
    try:
        return [float(x) for x in json.loads(market.get("outcomePrices") or "[]")]
    except (TypeError, ValueError):
        return []


# ---- order book ------------------------------------------------------------
def book(token_id):
    d = get(f"{CLOB}/book", {"token_id": str(token_id)})
    asks = sorted((float(a["price"]), float(a["size"])) for a in d.get("asks", []))
    bids = sorted(((float(b["price"]), float(b["size"])) for b in d.get("bids", [])), reverse=True)
    return asks, bids


# ---- Polymarket US public catalog ------------------------------------------
def us_event(event_slug):
    try:
        d = get(f"{US}/events", {"slug": event_slug}, tries=2)
    except Exception:
        return None
    evs = d.get("events") or []
    return evs[0] if evs and evs[0].get("slug") == event_slug else None


# ---- game slugs: international <-> Polymarket US ------------------------------------------------------------------
# Dec 14: Polymarket US uses different team codes than the international site for some teams, so the shared-slug
# lookup missed every game with them (e.g. intl nba-lac-sas = US nba-lac-sa). Map intl code -> US code per league.
TEAM_ALIASES = {
    "nba": {"gsw": "gs", "nop": "no", "nyk": "ny", "phx": "pho", "sas": "sa"},
    "nhl": {"cal": "cgy", "lak": "la", "las": "veg", "nsh": "nas", "utah": "uta", "wsh": "was"},
    "nfl": {"la": "lar"},
    "epl": {"bou": "bor", "bri": "bha", "che": "cfc", "mac": "mnc", "mun": "mnu"},
    "lal": {"bar": "fcb", "bil": "ath", "mad": "atm", "mala": "mal", "rea": "rma"},
    "bun": {"b04": "lev", "bay": "fcb", "dor": "bvb", "ein": "fra", "fre": "scf", "lei": "rbl", "moe": "bmg",
            "uni": "unb", "wer": "bre"},
}
_GAME = re.compile(r"^([a-z0-9]+)-([a-z0-9]+)-([a-z0-9]+)-(\d{4}-\d\d-\d\d)$")


def us_days(lg, day, step=-1):
    """Dates to try on the other site: Polymarket US dates night NFL games a day earlier (step=1 goes US -> international)."""
    return [day] + ([(dt.date.fromisoformat(day) + dt.timedelta(days=step)).isoformat()] if lg == "nfl" else [])


def _other_slugs(slug, codes, step):
    m = _GAME.match(slug or "")
    if not m:
        return [slug]
    lg, a, b, day = m.groups()
    names = [dict.fromkeys((t, codes(lg).get(t, t))) for t in (a, b)]   # own code first, then the other site's
    return [f"{lg}-{x}-{y}-{d}" for d in us_days(lg, day, step) for x, y in itertools.product(*names)]


def us_slugs(slug):
    """Polymarket US event slugs an international game slug can have, the same slug first."""
    return _other_slugs(slug, lambda lg: TEAM_ALIASES.get(lg, {}), -1)


def intl_slugs(slug):
    """The reverse: international slugs a Polymarket US game slug can have."""
    return _other_slugs(slug, lambda lg: {u: i for i, u in TEAM_ALIASES.get(lg, {}).items()}, 1)
