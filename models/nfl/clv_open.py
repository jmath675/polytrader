"""Model vs the OPENING line: does the line move toward the model (CLV), and how do bets at the open do?
Open = ESPN open/initial spread (home perspective, negative = home favored); close = nflverse spread_line."""
import gzip, json, numpy as np, pandas as pd
def num(x):
    try: return float(str(x).replace("+", ""))
    except (TypeError, ValueError): return None
op = {}
for l in gzip.open("data/espn_odds.jsonl.gz", "rt"):
    r = json.loads(l)
    for it in r["items"] or []:
        v = num((((it.get("homeTeamOdds") or {}).get("open") or {}).get("pointSpread") or {}).get("american"))
        if v is None: v = it.get("initialSpread")
        if v is not None: op[int(r["espn"])] = -float(v); break   # to nflverse convention: + = home favored
q = pd.read_csv("data/preds_qb.csv"); t = pd.read_csv("data/preds_team.csv")[["game_id", "pred_margin"]].rename(columns={"pred_margin": "pred_team"})
d = q.merge(t, on="game_id"); d["open"] = d.espn.map(op); d = d.dropna(subset=["open", "spread_line"])
print(f"games with an opening line: {len(d)} ({d.season.min()}-{d.season.max()})")
mae = lambda x: np.mean(np.abs(x))
print(f"MAE: model {mae(d.result - d.pred_margin):.2f}  open {mae(d.result - d.open):.2f}  close {mae(d.result - d.spread_line):.2f}")
move = d.spread_line - d.open
for col, lab in (("pred_team", "team only"), ("pred_margin", "team + QB")):
    e = d[col] - d.open
    print(f"\n{lab}: corr(model - open, open->close move) = {np.corrcoef(e, move)[0,1]:.3f}")
    for thr in (1, 2, 3, 4):
        s = abs(e) >= thr; sg = np.sign(e[s])
        clv = (move[s] * sg).mean(); r = ((d.result - d.open)[s] * sg); r = r[r != 0]
        print(f"  |model-open| >= {thr}: bets {s.sum():4d}  avg CLV {clv:+.2f} pts  ATS vs open {np.mean(r > 0):.3f}")
d.to_csv("data/preds_with_open.csv", index=False)
