"""Pull inputs for the Dec 14 ROI-idea tests (run from polytrader repo root).
1) trades.csv: the 5 kept traders' taker fills since Jun 13 with size (for 'bet bigger when they do').
2) usph.sqlite: US price history around each gated taker copy (t-15min..t+1min) and kickoff (gs-10min..gs+2min)."""
import sys, json, time, sqlite3, threading, pandas as pd
sys.path.insert(0, "."); sys.path.insert(0, "/mnt/project-files/polymarket/losing_markets/us_real")
from concurrent.futures import ThreadPoolExecutor
from polytrader import scout as S
import fetch_prices as F
O = "/mnt/project-files/polymarket/research/roi_ideas/"
F.db = sqlite3.connect(O + "usph.sqlite", check_same_thread=False)
F.db.execute("create table if not exists r (k text primary key, v text)")
names = {"VeryLucky888": "0x6d3c5bd13984b2de47c3a88ddc455309aab3d294", "HomeRunHazard": "0x5268527977f700f9bf9b6d5cd843859e4e70135d"}
for f in ("state/scout_millionaires.json", "state/scout_clv.json", "state/scout.json"):
    for w, v in (json.load(open(f)).get("pool") or {}).items():
        n = v.get("name") if isinstance(v, dict) else v
        if n in ("primm", "SimpleTony", "lukibazdonauki754"): names[n] = w
print(names, flush=True)
since = int(pd.Timestamp("2026-06-13").timestamp())
def trades(item):
    n, w = item; out, cur = [], None
    while True:
        p = {"user": w, "limit": 1000}
        if cur: p["cursor"] = cur
        d = S._get(f"{S.DATA}/trades", p) or {}; rows = d.get("data", [])
        out += [(n, r["timestamp"], r["token_id"], r["side"], r["size"], r["price"], r.get("transaction_hash")) for r in rows if r["timestamp"] >= since]
        if not rows or rows[-1]["timestamp"] < since or not d.get("pagination", {}).get("has_more"): break
        cur = d["pagination"]["next_cursor"]
    print(n, len(out), flush=True); return out
def prices():
    x = pd.read_pickle("/mnt/project-files/polymarket/losing_markets/us_real/sizing_input.pkl")
    jobs = [(r.us_slug, int(r.ts) - 900, int(r.ts) + 60) for r in x.itertuples()]
    jobs += [(r.us_slug, int(r.ts + r.hours_before * 3600) - 600, int(r.ts + r.hours_before * 3600) + 120) for r in x.itertuples() if r.hours_before == r.hours_before]
    with ThreadPoolExecutor(8) as ex: list(ex.map(lambda j: F.ph(*j), jobs))
    print("prices done", len(jobs), flush=True)
th = threading.Thread(target=prices); th.start()
with ThreadPoolExecutor(5) as ex: rows = sum(ex.map(trades, names.items()), [])
pd.DataFrame(rows, columns=["trader", "ts", "token_id", "side", "size", "price", "tx"]).to_csv(O + "trades.csv", index=False)
th.join(); print("done", flush=True)
