"""Model vs closing line: accuracy, blend, and simulated ATS / totals bets at the close (-110)."""
import sys, numpy as np, pandas as pd
rows = []
for s in [int(x) for x in sys.argv[1:]] or [2024, 2025, 2026, 2027]:
    p = pd.read_csv(f"data/cbb/preds_{s}.csv.gz", parse_dates=["day"]); l = pd.read_csv(f"data/cbb/lines_{s}.csv.gz")
    d = p.merge(l, on="event_id").dropna(subset=["pred_margin", "close_spread", "close_total"])
    d["season"] = s; d["mkt_margin"] = -d.close_spread
    d = d[d.day >= d.day.min() + pd.Timedelta(days=30)]  # skip the first month (ratings unsettled)
    rows.append(d)
d = pd.concat(rows)
mae = lambda x: np.mean(np.abs(x))
print(f"games {len(d)}")
print(f"margin MAE  model {mae(d.margin - d.pred_margin):.2f}  close {mae(d.margin - d.mkt_margin):.2f}  open {mae(d.margin + d.open_spread):.2f}")
print(f"total  MAE  model {mae(d.total - d.pred_total):.2f}  close {mae(d.total - d.close_total):.2f}  open {mae(d.total - d.open_total):.2f}")
for w in (0.1, 0.2, 0.3, 0.5):
    print(f"blend w={w}: margin MAE {mae(d.margin - (w*d.pred_margin + (1-w)*d.mkt_margin)):.3f}")
# does the model predict where the close lands, from the open?
o = d.dropna(subset=["open_spread"]); mv = (-o.close_spread) - (-o.open_spread); edge_open = o.pred_margin - (-o.open_spread)
print(f"corr(model edge vs open, line move open->close) = {np.corrcoef(edge_open, mv)[0,1]:.3f}  (n={len(o)})")
print("\nATS at close, bet the side the model likes when |model - close| >= t (push excluded):")
for t in (0, 2, 4, 6, 8):
    e = d.pred_margin - d.mkt_margin; b = d[abs(e) >= t]; e = e[abs(e) >= t]
    res = (b.margin - b.mkt_margin) * np.sign(e); res = res[res != 0]
    print(f"  t={t}: bets {len(res):5d}  win {np.mean(res > 0):.3f}")
print("\nATS vs OPEN line:")
for t in (0, 2, 4, 6):
    e = o.pred_margin + o.open_spread; b = o[abs(e) >= t]; e = e[abs(e) >= t]
    res = (b.margin + b.open_spread) * np.sign(e); res = res[res != 0]
    clv = ((-b.close_spread) - (-b.open_spread)) * np.sign(e)
    print(f"  t={t}: bets {len(res):5d}  win {np.mean(res > 0):.3f}  avg CLV {clv.mean():+.2f} pts")
print("\nTotals at close:")
for t in (0, 3, 6, 9):
    e = d.pred_total - d.close_total; b = d[abs(e) >= t]; e = e[abs(e) >= t]
    res = (b.total - b.close_total) * np.sign(e); res = res[res != 0]
    print(f"  t={t}: bets {len(res):5d}  win {np.mean(res > 0):.3f}")
