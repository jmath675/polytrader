"""CBB version of trust_nfl: does the CBB model agreeing with a followed trader's pick predict a win?
Model: data/cbb/preds_v2_2027.csv.gz (point-in-time, calibrated; sd margin 11.19, total 16.59).
Market -> ESPN game: data/cbb/pm_markets_2027.csv (slug, event_id, team_is_home). Picks: sandbox fills since Nov 30,
first BUY/SKIP per trader x market x side, pre-game, full-game ML / spread / O-U only."""
import sys, re, math, pandas as pd
from polytrader import fills
from models.nfl.tests.trust_nfl import report

PREDS = sys.argv[1] if len(sys.argv) > 1 else "data/cbb/preds_v2_2027.csv.gz"
PM = sys.argv[2] if len(sys.argv) > 2 else "data/cbb/pm_markets_2027.csv"
SDM, SDT = 11.19, 16.59
phi = lambda z: 0.5 * (1 + math.erf(z / math.sqrt(2)))

def trust_row(title, outcome, home_name, g):
    """-> (market, trust, won) or None. home_name = Polymarket name of the ESPN home team."""
    m, mu, res, tot = g.pred_margin, g.pred_total, g.home_score - g.away_score, g.home_score + g.away_score
    sp = re.fullmatch(r"Spread: (.+) \(([+-]?[\d.]+)\)", title)
    ou = re.fullmatch(r".+ vs\. .+: O/U ([\d.]+)", title)
    if ou:
        L = float(ou.group(1)); over = outcome == "Over"
        if outcome not in ("Over", "Under") or tot == L: return None
        p = 1 - phi((L - mu) / SDT); return "total", p if over else 1 - p, int((tot > L) == over)
    if re.search(r": (1H|2H|Team|.*Half)", title): return None
    s = 1 if outcome == home_name else -1          # sign for the side bought
    if sp:
        fav, L = sp.group(1), float(sp.group(2))
        x = L if outcome == fav else -L               # handicap applied to the side bought
        d = s * res + x
        return (None if d == 0 else ("spread", phi((s * m + x) / SDM), int(d > 0)))
    if not re.fullmatch(r".+ vs\. .+", title): return None
    return "moneyline", phi(s * m / SDM), int(s * res > 0)

if __name__ == "__main__":
    pr = pd.read_csv(PREDS, parse_dates=["date"]).set_index("event_id")
    pm = pd.read_csv(PM).dropna(subset=["event_id"])
    ml = pm[pm.kind == "moneyline"].drop_duplicates("slug")
    home = {r.slug: (int(r.event_id), r.team if r.team_is_home else r.other) for r in ml.itertuples()}
    f = pd.DataFrame(fills.rows())
    f = f[f.event_slug.astype(str).str.startswith("cbb-") & f.action.isin(["BUY", "SKIP"])].drop_duplicates(["trader", "market_slug", "outcome"])
    f["p"] = pd.to_numeric(f.trader_price, errors="coerce")
    rows, miss = [], 0
    for r in f.itertuples():
        h = home.get(r.event_slug)
        if not h or h[0] not in pr.index: miss += 1; continue
        g = pr.loc[h[0]]
        if pd.isna(g.home_score) or pd.Timestamp(r.time_utc, tz="UTC") >= g.date or not 0.02 < r.p < 0.98: continue
        if r.outcome not in ("Over", "Under") and r.outcome not in (h[1], *pm[pm.slug == r.event_slug][["team", "other"]].values.ravel()): continue
        t = trust_row(r.title, r.outcome, h[1], g)
        if t: rows.append({"game_id": str(h[0]), "market": t[0], "trust": t[1], "won": t[2], "trader": r.trader, "price": r.p})
    d = pd.DataFrame(rows)
    d["edge"] = d.trust - d.price
    d["roi"] = d.won / d.price - 1
    d["roi_fee"] = d.won / (d.price + 0.0695 * d.price * (1 - d.price)) - 1
    d.to_csv("models/cbb/tests/trust_cbb_bets.csv.gz", index=False)
    out = "# CBB model trust vs followed traders' picks (backtest)\n\n" + f"(picks with no matched ESPN game: {miss})\n\n" + report(d, "Followed traders, sandbox fills since Nov 30")
    open("models/cbb/tests/TRUST_CBB.md", "w").write(out); print(out)
