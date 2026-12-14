"""Trader profile objects and a walk-forward test of profile-based copy filters.

A TraderProfile is built only from a trader's copies that had settled before the moment it is used
(settle = game start + 4h), so every filter below is point-in-time, no look-ahead.

Profile fields: overall copy ROI (shrunk), CLV, ROI/CLV per sector (sport x market type, timing, price band),
last-50 ROI (form) and the current win/loss streak.

Usage: python3 tools/profiles.py [kept5|pool14|wide ...]   (results -> research/profiles/)
"""
import collections, heapq, json, os, sys
import numpy as np, pandas as pd

P = "/mnt/project-files/polymarket/"
OUT = P + "research/profiles/"
FEE = 0.0695           # Polymarket US taker fee rate
K = 20                 # shrink toward 0 with K phantom breakeven bets
SECTORS = ("mkt", "timing", "band")


class TraderProfile:
    def __init__(self, name):
        self.name = name
        self.n, self.s = 0, 0.0
        self.clv_n, self.clv_s = 0, 0.0
        self.sec = collections.defaultdict(lambda: [0, 0.0, 0, 0.0])  # (dim, value) -> n, roi sum, clv n, clv sum
        self.last = collections.deque(maxlen=50)
        self.streak = 0  # +k = k wins in a row, -k = k losses in a row

    def add(self, b):
        """Record one settled copy b (dict with roi, clv_c and the sector keys)."""
        self.n += 1; self.s += b["roi"]; self.last.append(b["roi"])
        win = b["roi"] > 0
        self.streak = (self.streak + 1 if self.streak > 0 else 1) if win else (self.streak - 1 if self.streak < 0 else -1)
        has_clv = b["clv_c"] == b["clv_c"]  # not NaN
        if has_clv: self.clv_n += 1; self.clv_s += b["clv_c"]
        for d in SECTORS:
            a = self.sec[(d, b[d])]; a[0] += 1; a[1] += b["roi"]
            if has_clv: a[2] += 1; a[3] += b["clv_c"]

    def roi(self): return self.s / (self.n + K)
    def clv(self): return self.clv_s / self.clv_n if self.clv_n else np.nan
    def form(self): return np.mean(self.last) if len(self.last) == self.last.maxlen else np.nan

    def sector(self, dim, val):
        """Sector ROI shrunk toward the trader's own overall ROI (not toward 0)."""
        n, s, cn, cs = self.sec.get((dim, val), (0, 0.0, 0, 0.0))
        return n, (s + K * self.roi()) / (n + K), (cs / cn if cn else np.nan)

    def to_dict(self, min_n=20):
        secs = [{"dim": d, "value": v, "bets": n, "roi": round(s / n, 4), "clv_c": round(cs / cn, 2) if cn else None}
                for (d, v), (n, s, cn, cs) in self.sec.items() if n >= min_n]
        secs.sort(key=lambda x: -x["roi"])
        return {"trader": self.name, "bets": self.n, "roi_raw": round(self.s / self.n, 4) if self.n else None,
                "roi_shrunk": round(self.roi(), 4), "clv_c": None if np.isnan(self.clv()) else round(self.clv(), 2),
                "last50_roi": None if np.isnan(self.form()) else round(self.form(), 4), "streak": self.streak,
                "best_sectors": [x for x in secs if x["roi"] > 0][:5], "worst_sectors": [x for x in secs if x["roi"] < 0][-5:]}


def walk(df):
    """Score every bet with its trader's profile as of the bet time. Returns features per bet + final profiles."""
    df = df.sort_values("t").reset_index(drop=True)
    prof, pend, feats = {}, [], []
    recs = df.to_dict("records")
    for i, b in enumerate(recs):
        while pend and pend[0][0] <= b["t"]:
            _, j = heapq.heappop(pend); r = recs[j]; prof[r["trader"]].add(r)
        p = prof.setdefault(b["trader"], TraderProfile(b["trader"]))
        f = {"n": p.n, "roi_shr": p.roi(), "clv": p.clv(), "clv_n": p.clv_n, "form": p.form(), "streak": p.streak}
        for d in SECTORS:
            f[d + "_n"], f[d + "_shr"], f[d + "_clv"] = p.sector(d, b[d])
        feats.append(f)
        heapq.heappush(pend, (b["settle_t"], i))
    for _, j in pend: prof[recs[j]["trader"]].add(recs[j])  # final profiles use everything
    return pd.concat([df, pd.DataFrame(feats)], axis=1), prof


def tag(df):
    df["band"] = pd.cut(df.price, [0, .35, .5, .65, 1], labels=["15-35c", "35-50c", "50-65c", "65-85c"]).astype(str)
    h = df.hours_before
    df["timing"] = np.where(h.isna(), "no start", np.where(h < 12, "same day", np.where(h < 48, "12-48h", "2d+")))
    df["settle_t"] = np.where(h.notna(), df.t + h.fillna(0) * 3600 + 4 * 3600, df.t + 86400)
    return df


def mtype(title):
    t = str(title)
    return "total" if "O/U" in t else "spread" if t.lower().startswith("spread") else "ml"


def copy_roi(payout, px): return payout / (px + FEE * px * (1 - px)) - 1


def load(name):
    if name == "kept5":   # live traders' pre-game taker entries, 6 months; copy = intl price 30s later +0.5c, gate <= trader price
        lm = P + "losing_markets/"
        e = pd.concat([pd.read_csv(lm + f) for f in ("entries.csv", "entries_SimpleTony.csv")]).dropna(subset=["px30"])
        e["px"] = e.px30 + 0.005; e = e[e.px <= e.price + 1e-9]
        e = e.rename(columns={"ts": "t"}); e["roi"] = copy_roi(e.payout, e.px)
        e["mkt"] = e.event_slug.str.split("-").str[0] + " " + e.title.map(mtype)
    elif name == "pool14":  # Dec 4 pool, 180 days, US-listed, real-price copies
        e = pd.read_csv(P + "data/streaks_bets_clv.csv").rename(columns={"name": "trader", "timestamp": "t", "ret": "roi", "clv": "clv_c"})
        e["hours_before"] = (e.gs - e.t) / 3600
        e["mkt"] = e.event_slug.str.split("-").str[0] + " " + e.title.map(mtype)
    elif name == "wide":    # 1,174 wallets seen on US-listed markets, Aug-Dec, pre-game taker entries; copy = trader price +1c
        e = pd.read_csv(P + "usdisc/clv_entries.csv.gz")
        c = pd.read_csv(P + "usdisc/clv_close.csv.gz", dtype={"token_id": str})
        e["token_id"] = e.token_id.astype(str)
        e = e.merge(c, on=["token_id", "gs"], how="left")
        e["clv_c"] = (e.close - e.price) * 100
        e["clv_c"] = e.clv_c.where((e.close > 0.01) & (e.close < 0.99))
        e = e.rename(columns={"wallet": "trader"}); e["hours_before"] = (e.gs - e.t) / 3600
        e["roi"] = copy_roi(e.payout, e.price + 0.01)
    e = tag(e)
    return e[["trader", "t", "settle_t", "price", "roi", "clv_c", "hours_before", "mkt", "timing", "band"]].reset_index(drop=True)


def rules(f, wide):
    """Each rule = boolean mask over bets (+ optional stake). 'base' = the current approach for that pool."""
    base = (f.n >= 10) & (f.clv > 2) if wide else pd.Series(True, index=f.index)  # wide: scout's CLV > 2c admission
    good_mkt = (f.mkt_n >= 20) & (f.mkt_shr > 0)
    bad = lambda d: (f[d + "_n"] >= 20) & (f[d + "_shr"] < 0)
    form_ok = ~(f.form < 0)  # pause while last 50 < 0 (NaN = fewer than 50 settled -> allowed)
    score = f[["mkt_shr", "timing_shr", "band_shr"]].mean(axis=1)  # profile score: avg of the bet's 3 sector ROIs
    R = {
        "base (current approach)": base,
        "best sectors only (sport x type ROI > 0, 20+)": base & good_mkt,
        "skip bad sport x type": base & ~bad("mkt"),
        "skip bad sport x type / timing / price band": base & ~bad("mkt") & ~bad("timing") & ~bad("band"),
        "sector CLV > 0 (10+)": base & ~((f.mkt_n >= 10) & (f.mkt_clv <= 0)),
        "pause while last 50 < 0": base & form_ok,
        "skip after 3+ losses in a row": base & (f.streak > -3),
        "only after 3+ wins in a row": base & (f.streak >= 3),
        "profile score > 0": base & ~((f.mkt_n >= 20) & (score <= 0)),
        "profile score > 0 + pause last 50 < 0": base & ~((f.mkt_n >= 20) & (score <= 0)) & form_ok,
    }
    stake = {k: v.astype(float) for k, v in R.items()}
    stake["profile-sized (x clamp(1 + score/5%, 0.5, 2))"] = base * np.clip(1 + score.fillna(0) / 0.05, 0.5, 2)
    if wide:  # reference only: copying everyone, and profile filters with no CLV admission
        allb = pd.Series(1.0, index=f.index)
        stake["ref: copy everyone"] = allb
        stake["ref: everyone, profile score > 0"] = (~((f.mkt_n >= 20) & (score <= 0))).astype(float)
        stake["ref: everyone, trader ROI_shr > 0 & score > 0"] = ((f.n >= 20) & (f.roi_shr > 0) & ~((f.mkt_n >= 20) & (score <= 0))).astype(float)
    return stake


def report(name, f, rng=np.random.default_rng(0)):
    wide = name == "wide"
    f["day"] = pd.to_datetime(f.t, unit="s").dt.date
    f["month"] = pd.to_datetime(f.t, unit="s").dt.strftime("%Y-%m")
    warm = f.t >= f.t.min() + 30 * 86400  # first 30 days only build profiles
    f = f[warm].copy()
    S = rules(f, wide); base = S["base (current approach)"]
    bday = (base * f.roi * 10).groupby(f.day).sum()
    rows = []
    for rule, st in S.items():
        pnl = st * f.roi * 10
        dd = (pnl.groupby(f.day).sum() - bday).values
        bs = [dd[rng.integers(0, len(dd), len(dd))].sum() for _ in range(2000)]
        mon = (pnl.groupby(f.month).sum() / (st * 10).groupby(f.month).sum()).round(4)
        rows.append({"pool": name, "rule": rule, "bets": int((st > 0).sum()), "staked": round(st.sum() * 10),
                     "roi": round(pnl.sum() / (st.sum() * 10), 4) if st.sum() else np.nan, "pnl_$10": round(pnl.sum()),
                     "vs_base_$": round(pnl.sum() - bday.sum()), "vs_base_lo90": round(np.percentile(bs, 5)),
                     "vs_base_hi90": round(np.percentile(bs, 95)), **{"roi_" + m: v for m, v in mon.items()}})
    return pd.DataFrame(rows)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    allr = []
    for name in sys.argv[1:] or ["kept5", "pool14", "wide"]:
        f, prof = walk(load(name))
        r = report(name, f); allr.append(r)
        for x in r.to_dict("records"):
            print(f"{name:6} {x['rule']:48} {x['bets']:6} bets ROI {x['roi']:+.2%} P&L ${x['pnl_$10']:+,} "
                  f"vs base ${x['vs_base_$']:+,} [{x['vs_base_lo90']:+},{x['vs_base_hi90']:+}]", flush=True)
        keep = sorted(prof.values(), key=lambda p: -p.n)[:200]
        json.dump([p.to_dict() for p in keep], open(OUT + f"profiles_{name}.json", "w"), indent=1)
    pd.concat(allr).to_csv(OUT + "results.csv", index=False)
