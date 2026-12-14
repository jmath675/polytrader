"""Dec 14 ROI-idea tests on the gated taker copies (5 kept traders, Sep 26-Dec 9, real US asks 30s after the trader).
Rules are filters/exits on that base; day-bootstrap 90% range of the P&L change vs base."""
import json, sqlite3, bisect, numpy as np, pandas as pd
O = "/mnt/project-files/polymarket/research/roi_ideas/"; FEE = 0.0695
x = pd.read_pickle("/mnt/project-files/polymarket/losing_markets/us_real/sizing_input.pkl").reset_index(drop=True)
db = sqlite3.connect(O + "usph.sqlite"); H = {}
for k, v in db.execute("select k,v from r"):
    s = k.split("|")[0]; H.setdefault(s, []).extend(json.loads(v))
for s in H: H[s] = sorted({p["timestamp"]: p for p in H[s]}.values(), key=lambda p: p["timestamp"])
def px(slug, side, t, bid=False, maxage=600):
    h = H.get(slug) or []; ts = [p["timestamp"] for p in h]; i = bisect.bisect_right(ts, t) - 1
    if i < 0 or t - ts[i] > maxage: return np.nan
    key = ("shortPrice" if side == "long" else "longPrice") if bid else ("longPrice" if side == "long" else "shortPrice")
    v = h[i].get(key)
    if v is None or not 0.01 < float(v) < 0.99: return np.nan
    return 1 - float(v) if bid else float(v)
gs = x.ts + x.hours_before * 3600
x["ask_m5"] = [px(r.us_slug, r.us_side, r.ts - 300) for r in x.itertuples()]
x["bid_ko"] = [px(r.us_slug, r.us_side, g - 60, bid=True) if g == g else np.nan for r, g in zip(x.itertuples(), gs)]
sh = 10 / (x.px * (1 + FEE * (1 - x.px)))
x["roi_ko"] = (sh * x.bid_ko * (1 - FEE * (1 - x.bid_ko)) - 10) / 10
# conviction: trader's USDC on this token in its first 30s vs their median first-30s stake over the prior 60 days
t = pd.read_csv(O + "trades.csv", dtype={"token_id": str}); t = t[t.side == "BUY"]
first = t.groupby(["trader", "token_id"]).ts.transform("min"); t = t[t.ts <= first + 30]  # only what is visible when we copy (30s)
st = t.assign(usd=t["size"] * t.price).groupby(["trader", "token_id"]).agg(ts=("ts", "min"), usd=("usd", "sum")).reset_index().sort_values("ts")
st["med60"] = st.groupby("trader", group_keys=False).apply(lambda g: pd.Series(g.set_index(pd.to_datetime(g.ts, unit="s")).usd.rolling("60D", closed="left").median().values, index=g.index))
x["token_id"] = x.token_id.astype(str)
x = x.merge(st[["trader", "token_id", "usd", "med60"]], on=["trader", "token_id"], how="left")
x["conv"] = x.usd / x.med60
x["intl"] = x.px30  # Polymarket intl price 30s after (deeper book) as the 'fair price' proxy
x["day"] = pd.to_datetime(x.ts, unit="s").dt.date
print(len(x), "bets; have ask_m5", x.ask_m5.notna().sum(), "bid_ko", x.bid_ko.notna().sum(), "conv", x.conv.notna().sum(), flush=True)
rng = np.random.default_rng(0); rows = []
base = x.roi * 10; bday = base.groupby(x.day).sum()
def rule(name, mask=None, pnl=None, stake=None):
    stake = (mask.astype(float) if mask is not None else pd.Series(1.0, index=x.index)) if stake is None else stake
    pnl = (stake * x.roi * 10) if pnl is None else pnl * stake
    dd = (pnl.groupby(x.day).sum() - bday).reindex(bday.index, fill_value=0).values
    bs = [dd[rng.integers(0, len(dd), len(dd))].sum() for _ in range(2000)]
    r = {"rule": name, "bets": int((stake > 0).sum()), "roi": pnl.sum() / (stake.sum() * 10), "pnl": round(pnl.sum()),
         "vs_base": round(pnl.sum() - base.sum()), "lo90": round(np.percentile(bs, 5)), "hi90": round(np.percentile(bs, 95))}
    rows.append(r); print(f"{name:52} {r['bets']:5} bets ROI {r['roi']:+.2%} P&L ${r['pnl']:+,} vs base ${r['vs_base']:+,} [{r['lo90']:+},{r['hi90']:+}]", flush=True)
rule("base: gate ask <= trader price", x.roi == x.roi)
for c in (0.005, 0.01, 0.02): rule(f"#3 cushion: ask <= trader price - {c*100:g}c", x.px <= x.price - c + 1e-9)
for c in (0.0, 0.01): rule(f"#1 proxy: US ask <= intl price - {c*100:g}c", x.px <= x.intl - c + 1e-9)
k = x.conv.notna()
for c in (1.5, 3): rule(f"#2 only when stake >= {c}x their median", k & (x.conv >= c))
rule("#2 size x clamp(conv, 0.5, 3)", stake=np.clip(x.conv.fillna(1), 0.5, 3))
rule("#2 skip stake < 0.5x median", ~(k & (x.conv < 0.5)))
ko = x.roi_ko.notna()
rule("#4 sell at kickoff (all, hold if no bid)", pnl=pd.Series(np.where(ko, x.roi_ko, x.roi) * 10))
rule("#4 sell at kickoff only if in profit", pnl=pd.Series(np.where(ko & (x.roi_ko > 0), x.roi_ko, x.roi) * 10))
pre = x.price - x.ask_m5  # >0: price already rose before the trader bought (chasing)
rule("#5 first mover: no rise 5 min before trader", ~(pre > 0.005))
rule("#5 chaser only (risen >0.5c before)", pre > 0.005)
pd.DataFrame(rows).to_csv(O + "results.csv", index=False)
x.drop(columns=["day"]).to_pickle(O + "bets.pkl")
