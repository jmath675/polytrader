"""Does the NFL model's agreement with a trader's pick predict whether the pick wins?
Picks: (a) project data/bets.csv, NFL positions of 44 top traders Aug 27-Nov 29 2026 (pass its path as argv[1]);
(b) sandbox fills (followed traders' first BUY/SKIP per market). Pre-game entries only, ML / spread / O-U only.
ROI is per $1 at the trader's price, before copy costs; 'roi_fee' adds the US taker fee 0.0695*p*(1-p)."""
import sys, re, pandas as pd, numpy as np
from datetime import datetime, timezone
from polytrader import trust, fills

def score(df, title, outcome, slug, price, t):
    rows = []
    by_id = {g["game_id"]: g for g in trust.games()}
    for r in df.itertuples():
        s = trust.nfl_trust(getattr(r, title), getattr(r, outcome), getattr(r, slug))
        if not s: continue
        ts = pd.Timestamp(getattr(r, t)).tz_localize("UTC").to_pydatetime()
        if ts >= s["kickoff"]: continue
        w = trust.won(getattr(r, title), getattr(r, outcome), by_id[s["game_id"]])
        p = float(getattr(r, price))
        if w is None or not 0.02 < p < 0.98: continue
        rows.append({**{k: s[k] for k in ("game_id", "market", "trust")}, "trader": r.who, "price": p, "won": w})
    d = pd.DataFrame(rows)
    d["edge"] = d.trust - d.price
    d["roi"] = d.won / d.price - 1
    d["roi_fee"] = d.won / (d.price + 0.0695 * d.price * (1 - d.price)) - 1
    return d

def report(d, name):
    bands = pd.cut(d.edge, [-1, -0.10, -0.05, 0, 0.05, 0.10, 1], labels=["<-10c", "-10..-5c", "-5..0c", "0..5c", "5..10c", ">10c"])
    out = d.groupby(bands, observed=True).agg(n=("won", "size"), avg_trust=("trust", "mean"), avg_price=("price", "mean"),
                                               win=("won", "mean"), roi=("roi", "mean"), roi_fee=("roi_fee", "mean"))
    agree = d.edge > 0
    se = lambda x: x.std() / np.sqrt(len(x))
    lines = [f"## {name}: {len(d)} pre-game picks, {d.trader.nunique()} traders, {d.game_id.nunique()} games",
             out.round(3).to_string(),
             f"\nAgree (edge>0): n {agree.sum()}, ROI {d.roi[agree].mean():+.3f} (se {se(d.roi[agree]):.3f}) | "
             f"Disagree: n {(~agree).sum()}, ROI {d.roi[~agree].mean():+.3f} (se {se(d.roi[~agree]):.3f})",
             "By market (agree ROI / disagree ROI, n): " + "; ".join(
                 f"{m} {g.roi[g.edge > 0].mean():+.3f} / {g.roi[g.edge <= 0].mean():+.3f} ({len(g)})" for m, g in d.groupby("market"))]
    # per-game clustering check: same game, many traders -> treat each game x side once
    gs = d.assign(side_agree=agree).groupby(["game_id", "market", "side_agree"]).roi.mean().reset_index()
    lines.append(f"One row per game x market x agree (clustering check): agree {gs.roi[gs.side_agree].mean():+.3f} (n {gs.side_agree.sum()}), "
                 f"disagree {gs.roi[~gs.side_agree].mean():+.3f} (n {(~gs.side_agree).sum()})")
    # Brier: does the model beat the trader's price as a forecast?
    lines.append(f"Brier: model {((d.trust - d.won) ** 2).mean():.4f} vs price {((d.price - d.won) ** 2).mean():.4f} (lower is better)\n")
    return "\n".join(lines)

if __name__ == "__main__":
    parts = ["# NFL model trust vs trader picks (backtest)\n"]
    if len(sys.argv) > 1:
        b = pd.read_csv(sys.argv[1], usecols=["user_name", "wallet", "event_slug", "title", "outcome", "avg_price", "first_entry"])
        b = b[b.event_slug.astype(str).str.match(r"^nfl-\w+-\w+-\d{4}-\d\d-\d\d$")].assign(who=lambda x: x.user_name.fillna(x.wallet))
        d = score(b, "title", "outcome", "event_slug", "avg_price", "first_entry")
        d.to_csv("backtest/trust_nfl_bets.csv.gz", index=False)
        parts.append(report(d, "Top traders, Aug 27-Nov 29 (bets.csv, avg entry price)"))
        mid = d.game_id.str[5:7].astype(int) >= 9
        parts.append(report(d[~mid], "  first half: weeks 1-8"))
        parts.append(report(d[mid], "  second half: weeks 9+"))
    f = pd.DataFrame(fills.rows())
    f = f[f.event_slug.astype(str).str.startswith("nfl-") & f.action.isin(["BUY", "SKIP"])].drop_duplicates(["trader", "market_slug", "outcome"])
    f = f[pd.to_numeric(f.trader_price, errors="coerce").notna()].assign(who=lambda x: x.trader)
    d2 = score(f, "title", "outcome", "event_slug", "trader_price", "time_utc")
    if len(d2): parts.append(report(d2, "Followed traders, sandbox fills since Nov 30"))
    open("backtest/TRUST_NFL.md", "w").write("\n".join(parts))
    print("\n".join(parts))
