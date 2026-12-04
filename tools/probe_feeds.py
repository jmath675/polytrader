"""One-off probe (GitHub runner): can we see trades within seconds? Tests Polymarket's live activity websocket
(trades with wallet addresses) and public Polygon RPCs. Prints delay = receive time - trade timestamp."""
import asyncio, json, time, statistics, requests, websockets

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
            n += 1; first = first or m[:900]
            ts = p.get("timestamp")
            if ts: lags.append(time.time() - (ts / 1000 if ts > 1e12 else ts))
        print("WS first message:", first)
        print(f"WS trades in {secs}s: {n}; delay median {statistics.median(lags):.1f}s, p90 {sorted(lags)[int(.9*len(lags))]:.1f}s" if lags else f"WS trades {n}, no timestamps")

asyncio.run(ws_probe())
for u in ("https://polygon-rpc.com", "https://polygon-bor-rpc.publicnode.com", "https://polygon.drpc.org", "https://1rpc.io/matic"):
    try:
        r = requests.post(u, json={"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []}, timeout=10)
        print("RPC", u, r.status_code, r.text[:100])
    except Exception as e:
        print("RPC", u, "ERR", e)
