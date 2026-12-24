"""Every bet the top 20 traders placed, for the dashboard's Traders tab (Dec 24, user).

Top 20 = the pairs our main copy rule picks (state/scout_pairs.json), then the best copy returns in the weekly scout pool (state/scout_us.json).
One row per outcome bought: average price, dollars, size against their usual bet, result and how close it was.
trader-bets.yml runs this daily and publishes the file on the trader-bets branch; run.yml copies it next to the page.

    python -m polytrader.trader_bets out.json
"""
import datetime as dt
import json
import os
import re
import statistics
import sys
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor

from . import config as C, scout as S, sectors as SEC
from .dashboard import TZ

TOP = 20
UNIT_BETS, UNIT_MIN = 100, 10   # usual bet = median dollars of their previous 100 bets, once they have 10
LEAGUES = {"nba", "cbb", "wnba", "nfl", "cfb", "nhl", "mlb", "ufc"}
SCORED = {"moneyline", "spreads", "totals"}   # full-game markets: the only ones the final score can grade


def top_traders():
    """[(wallet, name, sports it is picked for or None, scout return or None)]"""
    pool = json.load(open(os.path.join(C.STATE, "scout_us.json")))["pool"]
    live = defaultdict(list)
    names = {w: v["name"] for w, v in pool.items()}
    for p in json.load(open(os.path.join(C.STATE, "scout_pairs.json")))["slices"]:
        live[p["wallet"]].append(p["sport"]); names[p["wallet"]] = p["name"]
    rest = sorted((w for w in pool if w not in live), key=lambda w: -pool[w]["ret"])
    return [(w, names[w], live.get(w), pool.get(w, {}).get("ret")) for w in [*live, *rest][:TOP]]


def fills(wallet):
    out, cur = [], None
    while True:
        d = S._get(f"{S.DATA}/trades", {"user": wallet, "limit": 1000} | ({"cursor": cur} if cur else {}))
        if d is None:
            raise RuntimeError(f"{wallet[:10]}: trades request failed")   # never publish a half-pulled trader
        rows = d.get("data", [])
        out += rows
        if not rows or not d.get("pagination", {}).get("has_more"):
            return out
        cur = d["pagination"]["next_cursor"]


def bets(rows):
    """One bet per outcome token bought, oldest first, with dollars, average price and units (None until UNIT_MIN bets)."""
    by = {}
    for r in sorted((r for r in rows if r["side"] == "BUY"), key=lambda r: r["timestamp"]):
        b = by.setdefault(str(r["token_id"]), {"ts": r["timestamp"], "cond": r["condition_id"], "title": r["title"] or "",
                                               "outcome": r["outcome"] or "", "i": r["outcome_index"],
                                               "event": r["event_slug"] or "", "usd": 0.0, "sh": 0.0})
        b["usd"] += float(r["size"]) * float(r["price"]); b["sh"] += float(r["size"])
    past, out = deque(maxlen=UNIT_BETS), []
    for b in by.values():
        if b["usd"] <= 0:
            continue
        b["price"] = b["usd"] / b["sh"]
        b["units"] = b["usd"] / statistics.median(past) if len(past) >= UNIT_MIN else None
        past.append(b["usd"]); out.append(b)
    return out


def markets(conds):
    """condition id -> result, line, type, start and the event's final score."""
    out = {}

    def pull(job):
        batch, closed = job
        ms = S._get(f"{S.GAMMA}/markets", [("condition_ids", c) for c in batch] + [("closed", closed), ("limit", 100)])
        if ms is None:
            raise RuntimeError("markets request failed")
        return ms
    for closed in ("true", "false"):
        todo = [c for c in conds if c not in out]
        with ThreadPoolExecutor(8) as ex:
            for ms in ex.map(pull, [(todo[i:i + 40], closed) for i in range(0, len(todo), 40)]):
                for m in ms:
                    e = (m.get("events") or [{}])[0]
                    px = [float(x) for x in json.loads(m.get("outcomePrices") or "[]")]
                    # games settled automatically have no UMA status, so a closed market at exactly 0/1 counts too (as in scout.payout)
                    done = m.get("closed") and px and (set(px) == {0.0, 1.0} or m.get("umaResolutionStatus") == "resolved")
                    out[m["conditionId"]] = {
                        "px": px if done else None,
                        "outcomes": json.loads(m.get("outcomes") or "[]"), "line": m.get("line"), "type": m.get("sportsMarketType"),
                        "q": m.get("question") or "", "start": S.ts_of(m.get("gameStartTime")),
                        "event": e.get("title") or "", "score": e.get("score") if e.get("ended") else None}
    return out


def final(score):
    """(first team, second team) from '125-132', or from an esports '000-000|2-1|Bo3'. None if it is anything else."""
    for part in str(score or "").split("|")[::-1]:
        m = re.fullmatch(r"\s*(\d+)\s*-\s*(\d+)\s*", part)
        if m:
            return int(m[1]), int(m[2])
    return None


def margin(m, i):
    """How far outcome i was past (+) or short of (-) winning, from the final score. None when it can't be known,
    or when the score disagrees with how the market settled."""
    s, px = final(m["score"]), m["px"]
    if not s or not px or m["type"] not in SCORED or px[i] not in (0.0, 1.0):
        return None
    teams = [t.strip().lower() for t in re.split(r"\s+vs\.?\s+", m["event"].split(" - ")[0].split(": ")[-1])]
    outs = [o.lower() for o in m["outcomes"]]
    if m["type"] == "totals":
        if m["line"] is None or outs != ["over", "under"]:
            return None
        v = sum(s) - abs(m["line"])
    else:
        yes_no = outs == ["yes", "no"]
        if yes_no:   # soccer: "Will Chelsea FC win on 2026-12-05?"
            t = re.match(r"will (.+?) win\b", m["q"].lower())
            name = t[1] if t else None
        else:
            name = outs[0]
        if len(teams) != 2 or name not in teams:
            return None
        k = teams.index(name)
        v = s[k] - s[1 - k]
        if m["type"] == "spreads":
            if m["line"] is None:
                return None
            v += m["line"]
        if yes_no and v == 0 and i == 1:
            return 0 if px[1] == 1.0 else None   # a draw: "No" wins
    v = v if i == 0 else -v
    return v if (v > 0) == (px[i] == 1.0) else None


def prefix(event):
    return event.split("-")[0].lower()


def row(b, m, soccer=()):
    """[day, sport, bet type, title, outcome, price, dollars, units, result, margin, in-game]; result is the payout, None = open."""
    m = m or {}
    pre = prefix(b["event"])
    game = " vs" in m.get("event", "")
    sport = ("soccer" if pre in soccer else "tennis" if pre == "itf" else SEC.sport_of(b["event"])) if game or pre in LEAGUES else "other"
    kind = "parlay" if " AND " in b["title"] else SEC.bet_type(b["title"], b["outcome"], b["price"]) if game else "futures"
    px = m.get("px")
    mg = margin(m, b["i"]) if m else None
    return [dt.datetime.fromtimestamp(b["ts"], TZ).strftime("%Y-%m-%d"), sport, kind, b["title"], b["outcome"],
            round(b["price"], 3), round(b["usd"], 2), None if b["units"] is None else round(b["units"], 2),
            px[b["i"]] if px else None, mg, int(bool(m.get("start") and b["ts"] >= m["start"]))]


def main():
    top = top_traders()
    with ThreadPoolExecutor(8) as ex:
        got = [bets(r) for r in ex.map(fills, [w for w, *_ in top])]
    mk = markets(list({b["cond"] for bs in got for b in bs}))
    # leagues sectors.py doesn't list (World Cup, Chile...): only soccer asks "Will X win on <date>?"
    soccer = {prefix(b["event"]) for bs in got for b in bs if re.search(r"^Will .+ win on \d{4}-\d\d-\d\d\?$", b["title"])
              and " vs" in mk.get(b["cond"], {}).get("event", "")}
    data = {"updated_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime()),
            "traders": [{"name": n, "wallet": w, "live": lv, "ret": ret, "bets": [row(b, mk.get(b["cond"]), soccer) for b in bs]}
                        for (w, n, lv, ret), bs in zip(top, got)]}
    with open(sys.argv[1], "w") as fh:
        json.dump(data, fh, separators=(",", ":"))
    rows = [r for t in data["traders"] for r in t["bets"]]
    print(f"{len(rows)} bets, {len(top)} traders, {sum(r[8] is not None for r in rows)} settled, "
          f"{sum(r[9] is not None for r in rows)} with a margin, {os.path.getsize(sys.argv[1]) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
