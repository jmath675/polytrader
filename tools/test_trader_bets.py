"""python3 tools/test_trader_bets.py : how close each bet was, unit sizes, and the Extended tab's ROI range."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader.trader_bets import bets, final, margin, row


def mk(type_, outs, px, score="125-132", line=None, q="", event="Spurs vs. Bucks"):
    return {"type": type_, "outcomes": outs, "px": px, "score": score, "line": line, "q": q, "event": event, "start": None}


T = ["Spurs", "Bucks"]
cases = [
    (mk("moneyline", T, [0, 1]), 0, -7), (mk("moneyline", T, [0, 1]), 1, 7),
    (mk("spreads", T, [0, 1], line=-13.5), 0, -20.5), (mk("spreads", T, [0, 1], line=-13.5), 1, 20.5),
    (mk("spreads", T[::-1], [1, 0], line=-1.5), 0, 5.5),                    # favorite listed second in the title
    (mk("totals", ["Over", "Under"], [1, 0], line=223.5), 1, -33.5),
    (mk("moneyline", T, [1, 0]), 0, None),                                  # score disagrees with the result: say nothing
    (mk("moneyline", T, None), 0, None), (mk("moneyline", T, [.5, .5]), 0, None),
    (mk("first_half_totals", ["Over", "Under"], [1, 0], line=110.5), 0, None),
    (mk("moneyline", ["Yes", "No"], [0, 1], "1-1", q="Will Chelsea FC win on 2026-12-05?", event="Chelsea FC vs. Liverpool FC"), 0, 0),
    (mk("moneyline", ["Yes", "No"], [0, 1], "1-1", q="Will Chelsea FC win on 2026-12-05?", event="Chelsea FC vs. Liverpool FC"), 1, 0),
]
for m, i, want in cases:
    m["px"] = m["px"] and [float(x) for x in m["px"]]
    assert margin(m, i) == want, (m, i, margin(m, i), want)
assert final("000-000|2-1|Bo3") == (2, 1) and final("7-5, 3-6") is None and final(None) is None

fill = lambda t, ts, size, price, side="BUY": {"token_id": t, "timestamp": ts, "size": size, "price": price, "side": side, "condition_id": "c",
                                               "title": "Spurs vs. Bucks", "outcome": "Bucks", "outcome_index": 1, "event_slug": "nba-sas-mil-2026-11-30"}
b = bets([fill(str(k), k, 100, .5) for k in range(10)] + [fill("x", 20, 100, .4), fill("x", 21, 300, .6), fill("x", 22, 50, .9, "SELL")])
assert b[9]["units"] is None and b[10]["usd"] == 220 and abs(b[10]["price"] - .55) < 1e-9 and b[10]["units"] == 220 / 50
r = row(b[10], cases[0][0])
assert r[1:3] == ["nba", "ml fav"] and r[8:] == [1.0, 7, 0], r

import pandas as pd
from backtest.extended import stat
s = stat(pd.DataFrame({"roi": [1.0, 1.0, -1.0, -1.0], "gross": [1.1] * 4, "event": [1, 1, 2, 2]}))
assert s[:2] == [4, 0.0] and s[2] > 1.38 and s[3] == 1.1, s   # two games, not four bets
print("trader bets ok")
