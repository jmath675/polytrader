"""One-off probe (GitHub runner): can we see trades within seconds? Tests Polymarket's live activity websocket
(trades with wallet addresses) and public Polygon RPCs. Prints delay = receive time - trade timestamp."""
import asyncio, collections, json, time, statistics, requests, websockets

ROWS = []   # every trade row the feed sent, in order

async def ws_probe(secs=60):
    async with websockets.connect("wss://ws-live-data.polymarket.com", open_timeout=20, ping_interval=10) as ws:
        await ws.send(json.dumps({"action": "subscribe", "subscriptions": [{"topic": "activity", "type": "trades"}]}))
        t0, n, lags, first = time.time(), 0, [], None
        while time.time() - t0 < secs:
            try: m = await asyncio.wait_for(ws.recv(), 15)
            except asyncio.TimeoutError: continue
            try: d = json.loads(m)
            except ValueError: continue
            p = d.get("payload") or {}
            if not p: continue
            n += 1; first = first or m[:900]; ROWS.append(p)
            ts = p.get("timestamp")
            if ts: lags.append(time.time() - (ts / 1000 if ts > 1e12 else ts))
        print("WS first message:", first)
        print(f"WS trades in {secs}s: {n}; delay median {statistics.median(lags):.1f}s, p90 {sorted(lags)[int(.9*len(lags))]:.1f}s" if lags else f"WS trades {n}, no timestamps")

def takers(rows, truth):
    """Can the feed itself tell who took the trade? truth = {tx: wallets} from the slower takerOnly API."""
    by, out = collections.defaultdict(list), collections.Counter()
    for r in rows: by[r["transactionHash"]].append(r["proxyWallet"].lower())
    for tx, ws in by.items():
        if tx in truth:
            out[f"{min(len(ws), 4)} rows: " + ("only takers" if set(ws) <= truth[tx] else "taker first" if ws[0] in truth[tx] else "taker last" if ws[-1] in truth[tx] else "taker elsewhere" if set(ws) & truth[tx] else "makers only")] += 1
    return dict(out)


def api_takers(since):
    truth, cur = collections.defaultdict(set), None
    for _ in range(60):
        d = requests.get("https://data-api.polymarket.com/v2/trades", params={"limit": 1000, **({"cursor": cur} if cur else {})}, timeout=30).json()
        rows, cur = d.get("data", []), (d.get("pagination") or {}).get("next_cursor")
        for r in rows: truth[r["transaction_hash"]].add(r["proxy_wallet"].lower())
        if not cur or not rows or float(rows[-1]["timestamp"]) < since: break
    return truth


assert takers([{"transactionHash": "t", "proxyWallet": w} for w in "AB"], {"t": {"a"}}) == {"2 rows: taker first": 1}
start = time.time() - 10
asyncio.run(ws_probe())
time.sleep(270)   # the API shows a trade 1-5 minutes late
print("WHO TOOK IT:", takers(ROWS, api_takers(start)), "of", len({r["transactionHash"] for r in ROWS}), "transactions")
for u in ("https://polygon-rpc.com", "https://polygon-bor-rpc.publicnode.com", "https://polygon.drpc.org", "https://1rpc.io/matic"):
    try:
        r = requests.post(u, json={"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []}, timeout=10)
        print("RPC", u, r.status_code, r.text[:100])
    except Exception as e:
        print("RPC", u, "ERR", e)
