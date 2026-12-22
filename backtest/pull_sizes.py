"""First-30s stake of every outcome bought by the traders in backtest/size_traders.txt (us_copies.csv.gz has no bet sizes).
Full wallets come from the history pull's checkpoints (bt_work/, Actions cache). Writes backtest/copy_sizes.csv.gz."""
import gzip, json, os
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

WORK = os.environ.get("BT_WORK", "bt_work")
os.environ.setdefault("POLY_CACHE", os.path.join(WORK, "http.sqlite"))
from polytrader import scout as S  # noqa: E402
from polytrader.conviction import first_stakes  # noqa: E402

HERE = os.path.dirname(__file__)
SINCE = int(pd.Timestamp("2025-09-01", tz="UTC").timestamp())   # 60 days before the backtest data starts
want = set(open(os.path.join(HERE, "size_traders.txt")).read().split())


def stakes(w):
    fills, cur = [], None
    while True:
        d = S._get(f"{S.DATA}/trades", {"user": w, "limit": 1000} | ({"cursor": cur} if cur else {}))
        if d is None:
            raise RuntimeError(f"{w[:10]}: trades request failed")   # never save a half-pulled trader
        rows = d.get("data", [])
        fills += [r for r in rows if r["timestamp"] >= SINCE]
        if not rows or rows[-1]["timestamp"] < SINCE or not d.get("pagination", {}).get("has_more"):
            break
        cur = d["pagination"]["next_cursor"]
    first_px = {}
    for r in sorted((r for r in fills if r["side"] == "BUY"), key=lambda r: r["timestamp"]):
        first_px.setdefault(str(r["token_id"]), r["price"])
    print(w[:10], len(fills), "fills", flush=True)
    return [(w[:10], ts, first_px[t], round(usd, 2)) for t, (ts, usd) in first_stakes(fills).items()]


if __name__ == "__main__":
    wallets = set()
    with gzip.open(os.path.join(WORK, "wallet_entries.jsonl.gz"), "rt") as f:
        for line in f:
            w = line[2:44]   # each line is ["0x...", [entries]]
            if w[:10] in want:
                wallets.add(w)
    print(len(wallets), "wallets for", len(want), "prefixes")
    with ThreadPoolExecutor(8) as ex:
        rows = [r for rs in ex.map(stakes, sorted(wallets)) for r in rs]
    pd.DataFrame(rows, columns=["trader", "ts", "price", "usd"]).to_csv(
        os.path.join(HERE, "copy_sizes.csv.gz"), index=False, compression="gzip")
