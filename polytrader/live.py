"""Idea 1 (Dec 4): see watched traders' trades about 1 second after they happen.

Listens to Polymarket's public live activity websocket (every trade, with the trader's wallet; probe on a
GitHub runner: median delay 0.9s, no API key, no request quota). Trades by wallets any book watches are
appended to state/live_queue.jsonl; the sandbox loop runs `python -m polytrader.run --fast` as soon as that
file is non-empty. The 15-20s polling path stays on as a backup.
"""
import asyncio
import json
import os
import time

import websockets

from . import config as C

URL = "wss://ws-live-data.polymarket.com"
QUEUE = os.path.join(C.STATE, "live_queue.jsonl")
_watch, _watch_t = set(), 0.0


def watched():
    global _watch, _watch_t
    if time.time() - _watch_t > 60:
        try:
            from . import run
            _watch = {w.lower() for b, cfg in C.BOOKS.items() for w in run.book_wallets(b, cfg)} | run.real_wallets()
        except Exception as e:
            print("watch list error:", e, flush=True)
        _watch_t = time.time()
    return _watch


def to_trade(p):
    """Websocket payload -> the shape of a data-api activity row that run.handle() expects."""
    return {"type": "TRADE", "side": p.get("side"), "token_id": str(p.get("asset")), "condition_id": p.get("conditionId"),
            "price": float(p.get("price") or 0), "size": float(p.get("size") or 0), "timestamp": int(p.get("timestamp") or 0),
            "title": p.get("title", ""), "outcome": p.get("outcome", ""), "event_slug": p.get("eventSlug", ""),
            "slug": p.get("slug", ""), "transaction_hash": p.get("transactionHash", ""), "seen_ts": time.time()}


async def listen(until):
    n = 0
    while time.time() < until:
        try:
            async with websockets.connect(URL, open_timeout=20, ping_interval=10, max_size=2 ** 22) as ws:
                await ws.send(json.dumps({"action": "subscribe", "subscriptions": [{"topic": "activity", "type": "trades"}]}))
                print("live feed connected", flush=True)
                while time.time() < until:
                    try:
                        m = await asyncio.wait_for(ws.recv(), 30)
                    except asyncio.TimeoutError:
                        continue
                    try:
                        p = json.loads(m).get("payload") or {}
                    except (ValueError, AttributeError):
                        continue
                    w = (p.get("proxyWallet") or "").lower()
                    if w and w in watched():
                        with open(QUEUE, "a") as f:
                            f.write(json.dumps({"wallet": w, "trade": to_trade(p)}) + "\n")
                        n += 1
                        print(f"queued {p.get('side')} {p.get('title', '')[:50]} by {w[:10]} ({n} so far)", flush=True)
        except Exception as e:
            print("live feed error, reconnecting:", e, flush=True)
            await asyncio.sleep(3)


if __name__ == "__main__":
    import sys
    asyncio.run(listen(time.time() + float(sys.argv[1] if len(sys.argv) > 1 else 3600)))
