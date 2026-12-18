"""CBB v2: tuned ratings (lam 4, 150-day half-life, carry 0.9; picked on 2020-23 only), calibration slope + residual SD
fit on 2020-23, then cover probabilities. Held-out test = 2024-27 vs ESPN (DraftKings) open/close lines."""
import ratings as R, numpy as np, pandas as pd
from math import erf
class norm:
    cdf = staticmethod(lambda z: 0.5 * (1 + np.vectorize(erf)(np.asarray(z) / 2**0.5)))
P = dict(lam=4.0, half_life=150.0); CARRY = 0.9
prior = None; allp = []
for s in range(2019, 2028):
    res, prior = R.run(s, prior, carry=CARRY, **P)
    res["season"] = s; res["margin"] = res.home_score - res.away_score; res["total"] = res.home_score + res.away_score
    res["late"] = res.day >= res.day.min() + pd.Timedelta(days=30)
    allp.append(res)
d = pd.concat(allp).dropna(subset=["pred_margin"])
tr = d[d.season.between(2020, 2023) & d.late]
slope = np.polyfit(tr.pred_margin, tr.margin, 1)[0]
sd = np.std(tr.margin - slope * tr.pred_margin)
slope_t = np.polyfit(tr.pred_total - tr.pred_total.mean(), tr.total, 1)[0]
print(f"calibration (2020-23): margin slope {slope:.3f}, residual SD {sd:.2f}; total slope {slope_t:.3f}")
d["cal_margin"] = slope * d.pred_margin
d.to_csv("data/cbb/preds_v2_all.csv.gz", index=False)
L = pd.concat([pd.read_csv(f"data/cbb/lines_{s}.csv.gz") for s in range(2024, 2028)])
t = d[d.season >= 2024].merge(L, on="event_id").dropna(subset=["close_spread"])
t = t[t.late]
mae = lambda x: np.mean(np.abs(x))
print(f"\nheld-out 2024-27, n={len(t)}: margin MAE raw {mae(t.margin - t.pred_margin):.3f}  calibrated {mae(t.margin - t.cal_margin):.3f}"
      f"  open {mae(t.margin + t.open_spread):.3f}  close {mae(t.margin + t.close_spread):.3f}")
def ats(line, lab, ts=(0, 2, 4, 6, 8)):
    x = t.dropna(subset=[line])
    print(f"\nATS vs {lab} (calibrated model):")
    for th in ts:
        e = x.cal_margin + x[line]; b = x[abs(e) >= th]; e = e[abs(e) >= th]
        r = (b.margin + b[line]) * np.sign(e); r = r[r != 0]
        clv = ((b[line] - b.close_spread) * np.sign(e)).mean()
        w = np.mean(r > 0); se = np.sqrt(w * (1 - w) / len(r))
        print(f"  |edge|>={th}: n {len(r):5d}  win {w:.3f} ±{se:.3f}  avg CLV {clv:+.2f} pts" + ("  by season " + " ".join(f"{s}:{np.mean(r[b.season==s]>0):.3f}" for s in range(2024, 2028)) if th >= 4 else ""))
ats("open_spread", "OPEN"); ats("close_spread", "CLOSE")
# probability calibration: P(home covers close) from model vs actual, by bucket
t["p_cover"] = norm.cdf((t.cal_margin + t.close_spread) / sd)
x = t[(t.margin + t.close_spread) != 0]
x = x.assign(b=pd.cut(x.p_cover, [0, .35, .45, .55, .65, 1]), hit=(x.margin + x.close_spread) > 0)
print("\nP(home covers close): model bucket -> actual"); print(x.groupby("b", observed=True).hit.agg(["mean", "size"]).round(3).to_string())
