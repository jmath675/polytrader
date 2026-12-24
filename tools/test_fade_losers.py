"""python3 tools/test_fade_losers.py: the fade's price and fee, and that losers are picked only on steady losses."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pandas as pd
from backtest import fade_losers as F
from backtest.engine import DAY, FEE

e = pd.DataFrame({"us_ask30": [.6, .6], "payout": [1., 0.], "clv_c": [0., -10.]})
f = F.fade(e, .01)
cost = .41 + FEE * .41 * .59
assert abs(f.ask[0] - .41) < 1e-9 and f.roi[0] == -1 and abs(f.roi[1] - (1 / cost - 1)) < 1e-9   # their win is our loss
assert abs(f.fair[1] - (.5 / cost - 1)) < 1e-9   # their side closed at 50c, so ours is worth 50c

t0 = F.LOOK * DAY
def area(name, old, new):   # 30 bets in each half of the lookback, with these average returns
    return pd.DataFrame({"trader": name, "ts": [10 * DAY] * 30 + [100 * DAY] * 30, "own": [old] * 30 + [new] * 30, "clv_c": -1.0})
past = pd.concat([area("steady", -.1, -.2), area("one_bad_run", .1, -.5), area("winner", .1, .1), area("few", -.5, -.5).iloc[::2]])
assert list(F.losers(past, ["trader"], t0)) == ["steady"]
print("ok")
