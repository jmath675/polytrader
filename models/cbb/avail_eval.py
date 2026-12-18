"""Does player availability (players.py) improve the v2 model? Fit the points-per-unit factor on 2024, test on 2025-27.
actual = who really played (look-ahead upper bound); prev = who missed the team's previous game (known before the line)."""
import numpy as np, pandas as pd
D = "data/cbb"; mae = lambda x: np.mean(np.abs(x))
p = pd.read_csv(f"{D}/preds_v2_all.csv.gz", dtype={"event_id": str, "home_id": str, "away_id": str})
p = p[(p.season >= 2024) & p.late]
a = pd.concat([pd.read_csv(f"{D}/avail_{s}.csv.gz", dtype={"event_id": str, "team_id": str}) for s in range(2024, 2028)])
L = pd.concat([pd.read_csv(f"{D}/lines_{s}.csv.gz", dtype={"event_id": str}) for s in range(2024, 2028)])
for side in ("home", "away"):
    p = p.merge(a.rename(columns={"team_id": f"{side}_id", "avail_actual": f"{side}_act", "avail_prev": f"{side}_prev"}), on=["event_id", f"{side}_id"], how="left")
p = p.merge(L, on="event_id", how="left").fillna({"home_act": 0, "away_act": 0, "home_prev": 0, "away_prev": 0})
p["d_act"], p["d_prev"] = p.home_act - p.away_act, p.home_prev - p.away_prev
p["res"] = p.margin - p.cal_margin
tr, te = p[p.season == 2024], p[p.season >= 2025]
print(f"games: tune 2024 {len(tr)}, test 2025-27 {len(te)}; share of games with any regular out: {(te.d_act != 0).mean():.2f}")
for k in ("act", "prev"):
    b = np.sum(tr[f"d_{k}"] * tr.res) / np.sum(tr[f"d_{k}"] ** 2)  # points per Game Score unit, no intercept
    te = te.assign(**{f"m_{k}": te.cal_margin + b * te[f"d_{k}"]})
    print(f"\n[{k}] beta {b:.2f} pts per unit. Test MAE: v2 {mae(te.margin - te.cal_margin):.3f} -> {mae(te.margin - te[f'm_{k}']):.3f}"
          f"   (games with a change: n {int((te[f'd_{k}'] != 0).sum())}, {mae((te.margin - te.cal_margin)[te[f'd_{k}'] != 0]):.3f} -> {mae((te.margin - te[f'm_{k}'])[te[f'd_{k}'] != 0]):.3f})")
    x = te.dropna(subset=["open_spread", "close_spread"])
    print(f"  corr(adjustment, line move open->close) {np.corrcoef(b * x[f'd_{k}'], x.open_spread - x.close_spread)[0, 1]:.3f}"
          f"   corr(adjustment, result vs close) {np.corrcoef(b * x[f'd_{k}'], x.margin + x.close_spread)[0, 1]:.3f}")
    for line in ("open_spread", "close_spread"):
        for th in (2, 4, 6):
            e = x[f"m_{k}"] + x[line]; s = np.sign(e)[abs(e) >= th]; y = x[abs(e) >= th]
            r = ((y.margin + y[line]) * s); r = r[r != 0]
            print(f"  ATS vs {line[:5]} |edge|>={th}: n {len(r):5d} win {np.mean(r > 0):.3f} ±{np.sqrt(.25 / max(len(r), 1)):.3f}")
