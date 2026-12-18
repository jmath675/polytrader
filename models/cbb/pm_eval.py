"""v2 model vs Polymarket CBB prices, 2026-27 season so far (point-in-time predictions, prices from the last 48h before tip).
For each matched market (moneyline + most-traded spread rung): model probability for the named team vs the last traded
price at T-24h / T-6h / T-1h. Bet the side the model prefers by >= thr; cost = price + US taker fee 0.0695*p*(1-p),
mid/last price assumed (no spread paid), so results are optimistic."""
import numpy as np, pandas as pd
from math import erf
D = "data/cbb"; SD = 11.19
phi = np.vectorize(lambda z: 0.5 * (1 + erf(z / 2 ** 0.5)))
m = pd.read_csv(f"{D}/pm_markets_2027.csv", dtype={"event_id": str, "token": str}).dropna(subset=["event_id"])
p = pd.read_csv(f"{D}/preds_v2_2027.csv.gz", dtype={"event_id": str}).dropna(subset=["pred_margin", "home_score"])
x = m.merge(p[["event_id", "pred_margin", "home_score", "away_score"]], on="event_id")
x = x[x.team_is_home.notna()].copy(); x["team_is_home"] = x.team_is_home.astype(str).eq("True")
sgn = np.where(x.team_is_home, 1, -1)
x["tm_pred"] = sgn * x.pred_margin; x["tm_act"] = sgn * (x.home_score - x.away_score)
x["p_model"] = phi((x.tm_pred + x.line) / SD)
x["won"] = (x.tm_act + x.line) > 0; x = x[(x.tm_act + x.line) != 0]
pr = pd.read_csv(f"{D}/pm_prices_2027.csv.gz", dtype={"token": str}).sort_values("t")
x["tip_s"] = (pd.to_datetime(x.tip, utc=True) - pd.Timestamp(0, tz="UTC")) // pd.Timedelta("1s")
fee = lambda q: 0.0695 * q * (1 - q)
out = []
for h in (24, 6, 1):
    snap = pd.merge_asof(x.assign(t=x.tip_s - h * 3600).sort_values("t"), pr, on="t", by="token", direction="backward",
                         tolerance=12 * 3600).dropna(subset=["p"])
    snap = snap[snap.p.between(0.03, 0.97)]
    for kind in ("moneyline", "spreads"):
        s = snap[snap.kind == kind]
        brier = lambda q: np.mean((q - s.won) ** 2)
        out.append(f"\nT-{h}h {kind}: n {len(s)}  Brier price {brier(s.p):.4f}  model {brier(s.p_model):.4f}  50/50 blend {brier((s.p + s.p_model) / 2):.4f}")
        for thr in (0.03, 0.05, 0.08, 0.12):
            e = s.p_model - s.p; b = s[abs(e) >= thr]; buy_team = (e[abs(e) >= thr] > 0)
            q = np.where(buy_team, b.p, 1 - b.p); win = np.where(buy_team, b.won, ~b.won)
            roi = (win - q - fee(q)) / (q + fee(q))
            se = roi.std() / np.sqrt(max(len(roi), 1))
            out.append(f"  edge>={thr:.2f}: bets {len(b):4d}  hit {win.mean() if len(b) else 0:.3f}  avg price {q.mean() if len(b) else 0:.3f}  ROI {roi.mean() if len(b) else 0:+.3f} ±{se:.3f}")
print("\n".join(out))
