"""Predictions for upcoming CBB games -> state/cbb_preds.csv.
pred_margin / pred_total: the v3 model (v3.py). pred_margin_v2: the older model, kept so its paper track (cbb_early) stays comparable.
v2: ratings (ratings.py, lam 4, 150-day half-life, carry 0.9) refit on every final game so far,
margin x 0.936 and total x 0.819 + 25.58 (calibration fit on 2020-23); residual SD margin 11.19, total 16.59.
Also runs v4.py, the current line maker (data/cbb/model_lines.csv).
Also writes point-in-time (walk-forward, weekly refit) predictions for every game this season: data/cbb/preds_v2_2027.csv.gz.
P(home covers line L, L = home spread like -5.5) = Phi((pred_margin + L) / SD).
Usage: python models/cbb/predict.py [days_ahead=2]  (needs ESPN; runs in the cbb-model workflow)"""
import datetime as dt, sys, numpy as np, pandas as pd
from math import erf
sys.path.insert(0, "models/cbb")
import ratings as R, pull, v3, v4
P = dict(lam=4.0, half_life=150.0); CARRY, SLOPE, SD, SEASON = 0.9, 0.936, 11.19, 2027
T_SLOPE, T_INT, SD_TOTAL, SD_SMALL = 0.819, 25.58, 16.59, 16.3
phi = lambda z: 0.5 * (1 + erf(z / 2 ** 0.5))

def p_cover(pred_margin, home_line):
    """Probability the home team covers home_line (negative = home favored). Pushes ignored."""
    return phi((pred_margin + home_line) / SD)

def calibrate(df, margin, total):
    df["pred_margin"] = np.round(SLOPE * margin, 2); df["pred_total"] = np.round(T_SLOPE * total + T_INT, 1)
    df["p_home_win"] = [round(phi(m / SD), 3) for m in df.pred_margin]
    return df

def current_model():
    """Fit on every final game this season; also save this season's point-in-time predictions."""
    prior = None
    for s in range(2019, SEASON):
        _, prior = R.run(s, prior, carry=CARRY, **P)
    wf, _ = R.run(SEASON, prior, carry=CARRY, **P)
    wf = calibrate(wf, wf.pred_margin, wf.pred_total)
    wf["sd_margin"], wf["sd_total"] = SD, SD_TOTAL
    wf[["day", "date", "event_id", "home", "home_id", "away", "away_id", "neutral", "home_score", "away_score",
        "pred_margin", "pred_total", "p_home_win", "sd_margin", "sd_total"]].to_csv(f"data/cbb/preds_v2_{SEASON}.csv.gz", index=False)
    g = R.load(SEASON); asof = pd.Timestamp.now(tz="UTC").floor("D")
    prior = {t: (o * CARRY, d * CARRY) for t, (o, d) in prior.items()}
    return R.fit(g, asof, prior, **P)

if __name__ == "__main__":
    ahead = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    today = dt.date.today()
    up = pd.DataFrame([r for n in range(ahead) for r in pull.espn_day(today + dt.timedelta(n))])
    if up.empty: print("no games scheduled"); sys.exit()
    up = up[up.status == "STATUS_SCHEDULED"].copy()
    up["neutral"] = up.neutral.astype(str).eq("True")
    for c in ("home_id", "away_id"): up[c] = up[c].astype(int)
    margin, total = R.predict(up, current_model())
    up["pred_margin_v2"] = calibrate(up, margin, total).pred_margin
    failed, up["small_school"] = None, False
    try:
        m3, t3, up["small_school"] = v3.upcoming(up, SEASON)
        up["pred_margin"], up["pred_total"] = np.round(m3, 2), np.round(t3, 1)
    except Exception as x:   # v3 also needs a download; without it the v2 track must still go on
        failed = x; up["pred_margin"] = up["pred_total"] = np.nan
    up["p_home_win"] = [round(phi(m / (SD_SMALL if small else SD)), 3) for m, small in zip(up.pred_margin, up.small_school)]
    def home_spread(r):  # ESPN 'details' looks like "DUKE -5.5" (favorite and its line) or "EVEN"
        d = str(r.details or "")
        if d.upper() == "EVEN": return 0.0
        parts = d.rsplit(" ", 1)
        if len(parts) != 2: return None
        try: v = float(parts[1])
        except ValueError: return None
        return v if parts[0] == r.home_abbr else -v if parts[0] == r.away_abbr else None
    sp = up.apply(home_spread, axis=1)
    up["espn_home_spread"] = sp
    up["p_home_cover_espn"] = [round(p_cover(m, s), 3) if pd.notna(s) and pd.notna(m) else None for m, s in zip(up.pred_margin, sp)]
    cols = ["date", "event_id", "home", "away", "home_name", "away_name", "neutral", "pred_margin", "pred_total", "pred_margin_v2",
            "p_home_win", "espn_home_spread", "p_home_cover_espn", "over_under", "small_school"]
    up[cols].sort_values("date").to_csv("state/cbb_preds.csv", index=False)
    print(len(up), "games ->", "state/cbb_preds.csv")
    try: v4.lines(ahead)
    except Exception as x: failed = failed or x
    if failed: raise failed
