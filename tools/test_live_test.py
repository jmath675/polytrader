"""python3 tools/test_live_test.py: idea scoring uses new bets only, one a game, judged at exactly 100 and 300. No network."""
import csv, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np, pandas as pd
from backtest import live_test as L

mk = lambda edge, n: pd.DataFrame({"px": .5, "close": .5 + edge + np.tile([-.02, .02], n)[:n]})
assert L.judge(mk(.05, 99)) == ("", "", "waiting")                     # no number shown before 100
assert L.judge(mk(-.05, 100))[2] == "failed" and L.judge(mk(.05, 100))[1:] == ("", "waiting")
assert L.judge(mk(.05, 300))[2] == "passed" and L.judge(mk(.0174, 300))[2] == "failed"   # 1.74c only covers the fee
late = pd.concat([mk(.0174, 300), mk(.4, 500)])
assert L.judge(late)[2] == "failed"                                    # bets after the 300th can't rescue it
T = pd.Timestamp("2026-12-22").timestamp()
d = pd.DataFrame({"ts": [T - 1, T + 5, T + 6, T + 86400 * 9, T + 86400 * 9], "event": [1, 2, 2, 3, 4], "us_5m": [.5, .5, .5, .5, .4], "price": .5, "close": .6, "payout": 1})
with tempfile.TemporaryDirectory() as q:
    put = lambda n, day, body="return d": open(f"{q}/{n}.py", "w").write(f"WHAT, WRITTEN = 'w', '{day}'\ndef bets(d): {body}\n")
    put("a", "2026-12-01"); put("b", "2026-12-25"); put("c", "2026-12-25", "1/0"); put("_template", "x")
    L.main(q, f"{q}/out.csv", lambda: d)
    got = {r["idea"]: r for r in csv.DictReader(open(f"{q}/out.csv"))}
    assert got["a"]["new_bets"] == "2" and got["b"]["new_bets"] == "1" and "ZeroDivisionError" in got["c"]["verdict"], got   # never a bet before Dec 22
    put("d", "2026-12-25")
    try: L.main(q, f"{q}/out.csv", lambda: d); raise SystemExit("4 ideas should be refused")
    except AssertionError as e: assert "limit is 3" in str(e)
print("ok")
