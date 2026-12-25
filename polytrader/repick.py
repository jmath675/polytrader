"""The weekly re-pick strategy's own loop: copies its bettors' taken trades seconds after they happen (Dec 25).

The main cycle takes 1-2 minutes and reads trade lists that are cached for 5 minutes, so its copies go out about 4 minutes late,
when this strategy's edge is gone. This loop asks for the few picked bettors (state/repick.json) every 3 seconds, runs run.handle
with the strategy's rules, and keeps its paper, dry-run and real books in state/repick_book.json, which nothing else writes.

run.yml starts it, and stops it between two passes by creating /tmp/repick_stop. /tmp/state.lock keeps its writes and run.yml's
git steps apart (a rebase swaps the files under state/).

python -m polytrader.repick
"""
import fcntl
import os
import subprocess
import time

from shared import api
from . import config as C, live_orders, run as R

BOOK = os.path.join(C.STATE, "repick_book.json")
EVERY, SETTLE_EVERY = 3, 300
LOCK, STOP = "/tmp/state.lock", "/tmp/repick_stop"


def taken(wallet, since):
    """The wallet's taken BUYs since `since`, oldest first. Answers are cached for 5 minutes per question; `since` moves on, so each
    answer is fresh (a trade shows after about 3s)."""
    rows = api.get(f"{api.DATA}/trades", {"user": wallet, "limit": 200, "start": int(since)}, tries=2).get("data", [])
    return sorted(({**r, "token_id": str(r["token_id"])} for r in rows if r["side"] == "BUY"), key=lambda r: r["timestamp"])


def locked(fn, *a):
    with open(LOCK, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        return fn(*a)


def push():
    """Commit and push a real order right away: if the runner dies before the main cycle's commit, the next run must know of it."""
    subprocess.run('git add state && git commit -qm "re-pick order" && git pull --rebase -q origin "$GITHUB_REF_NAME" && git push -q '
                   '|| { git rebase --abort; git push -q; }', shell=True, timeout=60)


def step(pf, seen):
    """Handle every new taken trade of this week's bettors. seen = trades already handled by this process."""
    for x in R.repick_now():
        try:
            for t in taken(x["wallet"], time.time() - C.REPICK_BOOK["max_age_s"]):
                k = (t["transaction_hash"], t["token_id"])
                if k in seen: continue
                seen.add(k)
                locked(R.handle, pf["books"]["repick"], "repick", C.REPICK_BOOK, x["wallet"], x["name"], t)
                if live_orders.live() and C.REPICK_REAL and subprocess.run(
                        ["git", "status", "--porcelain", "state/live", "state/repick_book.json"], capture_output=True).stdout:
                    locked(push)
                print(f"{t['title'][:50]}: handled {time.time() - t['timestamp']:.1f}s after the trade", flush=True)
        except Exception as e:
            print(f"re-pick error: {type(e).__name__} {e}", flush=True)


def settle(pf):
    n = sum(len(b["positions"]) for b in pf["books"].values())
    R.settle_all(pf)
    if n != sum(len(b["positions"]) for b in pf["books"].values()):
        R.save(BOOK, pf)


def main():
    R.PORTFOLIO = BOOK   # run.handle saves here right after each bet
    pf = R._PF = R.load(BOOK, {"books": {}})
    pf["books"].setdefault("repick", {"cash": C.REPICK_BOOK["start_cash"], "start_cash": C.REPICK_BOOK["start_cash"],
                                      "realized_pnl": 0.0, "fees": 0.0, "positions": {}, "pending": {}})
    settled, seen = 0, set()
    while not os.path.exists(STOP):
        step(pf, seen)
        if time.time() - settled > SETTLE_EVERY:
            settled = time.time()
            locked(settle, pf)
        time.sleep(EVERY)


if __name__ == "__main__":
    main()
