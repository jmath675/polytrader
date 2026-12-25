"""One-off probe (GitHub runner), read-only: how fast and how complete are Polymarket's live trade feed and trade list?
Listens to the feed for 2 minutes while asking the trade list a fresh question every 2s, then compares the two."""
import asyncio, json, time, requests, websockets

V2, S = "https://data-api.polymarket.com/v2/trades", requests.Session()
key = lambda w, tx, tok: (w.lower(), tx, str(tok))
q = lambda v, p: round(sorted(v)[int(len(v) * p)], 1) if v else None
feed, listed = {}, {}


async def ws(secs):
    async with websockets.connect("wss://ws-live-data.polymarket.com", open_timeout=20, ping_interval=10, max_size=2 ** 22) as c:
        await c.send(json.dumps({"action": "subscribe", "subscriptions": [{"topic": "activity", "type": "trades"}]}))
        end = time.time() + secs
        while time.time() < end:
            try: p = json.loads(await asyncio.wait_for(c.recv(), 10)).get("payload") or {}
            except (asyncio.TimeoutError, ValueError, AttributeError): continue
            if p.get("proxyWallet"): feed.setdefault(key(p["proxyWallet"], p.get("transactionHash"), p.get("asset")), time.time() - int(p["timestamp"]))


def poll(secs):
    end = time.time() + secs
    while time.time() < end:
        r = S.get(V2, params={"limit": 1000, "start": int(time.time()) - 30}, timeout=20)
        for x in (r.json().get("data") or []) if r.ok else []:
            listed.setdefault(key(x["proxy_wallet"], x["transaction_hash"], x["token_id"]), time.time() - x["timestamp"])
        time.sleep(2)


def pages(a, b, taker):
    out, cur = set(), None
    for _ in range(40):
        d = S.get(V2, params={"limit": 1000, "start": a, "end": b, "taker_only": taker, **({"cursor": cur} if cur else {})}, timeout=30).json()
        out |= {key(x["proxy_wallet"], x["transaction_hash"], x["token_id"]) for x in d.get("data") or []}
        cur = (d.get("pagination") or {}).get("next_cursor")
        if not cur or not d["pagination"].get("has_more"): break
    return out


async def main():
    t = int(time.time())
    await asyncio.gather(ws(120), asyncio.to_thread(poll, 120))
    a, b = t + 20, t + 100
    await asyncio.sleep(20)
    takers = pages(a, b, "true"); everyone = pages(a, b, "false"); makers = everyone - takers
    print(f"feed: {len(feed)} rows, age s p50 {q(list(feed.values()), .5)} p90 {q(list(feed.values()), .9)}")
    print(f"fresh trade list: {len(listed)} rows, age s p50 {q(list(listed.values()), .5)} p90 {q(list(listed.values()), .9)}")
    print(f"in the 80s window: {len(takers)} taken trades, feed had {len(takers & feed.keys())}, polling had {len(takers & listed.keys())}")
    print(f"{len(makers)} resting fills, feed had {len(makers & feed.keys())}")

asyncio.run(main())
