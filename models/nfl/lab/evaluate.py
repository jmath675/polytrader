"""Shared out-of-sample test for NFL betting rules. Import and call test_rule().
A rule is a pandas Series aligned to games.csv rows: +1 = bet HOME against the spread, -1 = bet AWAY, 0 = no bet.
It must use only information known before kickoff (no result, no final score, nothing from the same game).
Scoring: vs the closing line (spread_line, + = home favored; home covers if result > spread_line). Pushes excluded.
Discovery = 2014-2020 seasons, holdout = 2021-2026. Break-even on Polymarket US after the taker fee ~51.7% (50c price);
at sportsbook -110 it is 52.4%. A rule is 'promising' only if: discovery win% > 53, holdout win% > 52.4, holdout n >= 100.
Also reports win% vs Polymarket 2026 in-week line at T-3d (pm_snapshots.csv) when there are 30+ bets."""
import numpy as np, pandas as pd, os
HERE = os.path.dirname(os.path.abspath(__file__))
G = pd.read_csv(os.path.join(HERE, "games.csv"))
_PM = pd.read_csv(os.path.join(HERE, "pm_snapshots.csv"))
_PM3 = _PM[_PM.snapshot == "T-3d"].set_index("game_id").home_spread
def _wins(sig, line, res):
    m = (sig != 0) & line.notna() & res.notna()
    r = (res[m] - line[m]) * sig[m]; r = r[r != 0]
    n = len(r); w = float((r > 0).mean()) if n else float("nan")
    ci = 1.96 * np.sqrt(w * (1 - w) / n) if n else float("nan")
    return n, w, ci
def test_rule(name, sig, df=G, verbose=True):
    sig = pd.Series(sig, index=df.index).fillna(0).astype(float)
    out = {"rule": name}
    for lab, m in (("disc", (df.season >= 2014) & (df.season <= 2020)), ("hold", df.season >= 2021)):
        n, w, ci = _wins(sig[m], df.spread_line[m], df.result[m]); out[f"{lab}_n"], out[f"{lab}_win"], out[f"{lab}_ci"] = n, round(w, 3), round(ci, 3)
    pm = df.game_id.map(_PM3); n, w, ci = _wins(sig, pm, df.result)
    out["pm_T3d_n"], out["pm_T3d_win"] = n, (round(w, 3) if n >= 30 else None)
    out["promising"] = bool(out["disc_win"] > 0.53 and out["hold_win"] > 0.524 and out["hold_n"] >= 100)
    if verbose: print(out)
    return out
def test_total_rule(name, sig, df=G, verbose=True):
    """Totals: +1 = bet OVER the closing total_line, -1 = UNDER. Same splits and bar."""
    sig = pd.Series(sig, index=df.index).fillna(0).astype(float); out = {"rule": name}
    for lab, m in (("disc", (df.season >= 2014) & (df.season <= 2020)), ("hold", df.season >= 2021)):
        n, w, ci = _wins(sig[m], df.total_line[m], df.total[m]); out[f"{lab}_n"], out[f"{lab}_win"], out[f"{lab}_ci"] = n, round(w, 3), round(ci, 3)
    out["promising"] = bool(out["disc_win"] > 0.53 and out["hold_win"] > 0.524 and out["hold_n"] >= 100)
    if verbose: print(out)
    return out
if __name__ == "__main__":
    test_rule("home every game", np.where(G.result.notna(), 1, 0))
    test_rule("model side when |model-close|>=2", np.where((G.pred_margin - G.spread_line).abs() >= 2, np.sign(G.pred_margin - G.spread_line), 0))
