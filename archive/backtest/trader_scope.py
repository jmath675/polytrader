"""Everything else the followed traders bet on: politics, other non-sports markets and in-game sports bets.
Reads the history pull's checkpoints (bt_work/, restored from the Actions cache) for the wallet prefixes in
backtest/scope_traders.txt and writes backtest/scope_entries.csv.gz.

Each resolved first entry (15-85c, one-sided) gets: scope (pregame / ingame / politics / other), own-price copy return
(trader price + 1c + US API fee) and, where the market is on Polymarket US, the gated US copy return 30s later.
"""
import gzip, json, os, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

WORK = os.environ.get("BT_WORK", "bt_work")
os.environ.setdefault("POLY_CACHE", os.path.join(WORK, "http.sqlite"))
from polytrader import scout as S, us_prices as U  # noqa: E402

HERE = os.path.dirname(__file__)
FEE = 0.0695
want = {l.strip() for l in open(os.path.join(HERE, "scope_traders.txt")) if l.strip()}


def jsonl(name):
    with gzip.open(os.path.join(WORK, name + ".jsonl.gz"), "rt") as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                pass


ents = [e for w, es in jsonl("wallet_entries") if w[:10] in want for e in es]
mk = {}
for _, v in jsonl("markets"):
    mk.update(v)
missing = sorted({e["condition_id"] for e in ents} - set(mk))
mk.update(S.markets(missing))
print(len(ents), "entries for", len({e["wallet"] for e in ents}), "wallets;", len(missing), "markets fetched", flush=True)

rows = []
for e in ents:
    m = mk.get(e["condition_id"])
    if not m or not (0.15 <= e["price"] <= 0.85) or e["other_side_held"]:
        continue
    p = S.payout(e, m, time.time())
    if p is None:
        continue
    gs = S.ts_of(m.get("game_start"))
    scope = ("politics" if S.is_election(e) else "pregame" if gs and e["timestamp"] < gs
             else "ingame" if gs else "other")
    bp = e["price"] + 0.01
    rows.append({"trader": e["wallet"][:10], "ts": e["timestamp"], "scope": scope, "event": e["event_slug"],
                 "title": e["title"], "price": e["price"], "payout": p, "own_roi": p / (bp + FEE * bp * (1 - bp)) - 1,
                 "hours_before": round((gs - e["timestamp"]) / 3600, 2) if gs else None, "_e": e, "_m": m})
print(len(rows), "resolved one-sided 15-85c entries", flush=True)


def us(r):  # pregame sports are already in us_copies.csv.gz
    if r["scope"] == "pregame":
        return None
    slug, side = U.match(r["_e"], r["_m"])
    return U.us_ask(slug, side, r["ts"] + 30) if slug else None


with ThreadPoolExecutor(16) as ex:
    asks = list(ex.map(us, rows))
for r, a in zip(rows, asks):
    r["us_ask30"] = a
    r["us_roi"] = (r["payout"] / (a + FEE * a * (1 - a)) - 1) if a is not None and a <= r["price"] + 1e-9 else None
    del r["_e"], r["_m"]
df = pd.DataFrame(rows)
df.to_csv(os.path.join(HERE, "scope_entries.csv.gz"), index=False, compression="gzip")
print(df.groupby("scope").agg(n=("own_roi", "size"), own=("own_roi", "mean"), us_n=("us_roi", "count"), us=("us_roi", "mean")).round(3))
