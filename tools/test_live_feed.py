"""python3 tools/test_live_feed.py: the live trade feed queues only watched bettors' trades and survives junk; paper fills read back in order. No network, writes only to a temp folder."""
import asyncio, json, os, sys, tempfile, time, types
sys.path.insert(0, "."); sys.modules["websockets"] = types.SimpleNamespace()   # the real one is only installed for the live job
from polytrader import fills as F, live as L  # noqa: E402

tmp = tempfile.mkdtemp()
L.QUEUE, L._watch, L._watch_t = os.path.join(tmp, "q.jsonl"), {"0xabc"}, time.time() + 999
trade = lambda w: json.dumps({"payload": {"proxyWallet": w, "side": "BUY", "asset": 12, "conditionId": "c", "price": "0.45", "size": 10, "timestamp": 5, "eventSlug": "nfl-a-b"}})


class Socket:
    """Sends these messages, then drops the connection."""
    def __init__(self): self.left = ["not json", "[]", "{}", trade("0xother"), trade("0xABC"), trade("0xabc").replace("BUY", "SELL")]
    async def __aenter__(self): return self
    async def __aexit__(self, *a): pass
    async def send(self, m): assert json.loads(m)["subscriptions"][0]["type"] == "trades"
    async def recv(self):
        if self.left: return self.left.pop(0)
        L.time = type("T", (), {"time": staticmethod(lambda: 9e9)}); raise ConnectionError("dropped")   # past the end time: listen() stops


async def nap(s): pass
real, L.time = L.time, type("T", (), {"time": staticmethod(lambda: 1.0)}); L._watch_t = 1.0
L.websockets.connect, sleep, L.asyncio.sleep = lambda *a, **k: Socket(), asyncio.sleep, nap
asyncio.run(L.listen(100)); L.asyncio.sleep, L.time = sleep, real
got = [json.loads(x) for x in open(L.QUEUE)]
assert [(g["wallet"], g["trade"]["side"]) for g in got] == [("0xabc", "BUY"), ("0xabc", "SELL")], got
t = got[0]["trade"]
assert (t["price"], t["size"], t["token_id"], t["event_slug"], t["type"]) == (0.45, 10.0, "12", "nfl-a-b", "TRADE")

F.DIR, F.ARCHIVE, F.LEGACY = os.path.join(tmp, "fills"), os.path.join(tmp, "old"), os.path.join(tmp, "none.csv")
assert not F.exists()
for day in ("2026-12-28", "2026-12-27", "2026-12-28"): F.write({"time_utc": day + " 10:00:00", "n": day[-2:], "extra": 1}, ["time_utc", "n"])
assert [r["n"] for r in F.rows()] == ["27", "28", "28"] and [r["n"] for r in F.rows("2026-12-28")] == ["28", "28"]
print("live feed ok")
