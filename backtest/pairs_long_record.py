"""Backtest of the live rule (top 5 trader x sport pairs, 120 days, 50+ copies, > 5%, shrunk), one bet a game, averaged over
7 re-pick days, and how much it moves with what counts in the score. python -m backtest.pairs_long_record (~15s)"""
import heapq,sys
import numpy as np,pandas as pd
from polytrader.scout import PAIR_MAX_ENTRIES
from .engine import DATA,DAY,drop_postponed,read_copies,first_quote_after,gate,weeks_for,copy_roi
def run(favs_in_score=True,postponed=True,skip_score=False,step0=None,order='pair first'):
    d=first_quote_after(pd.read_csv(DATA))
    if postponed:d=drop_postponed(d)
    d=d.assign(ask=d.us_ask30);d=d[gate(d)].copy();d['roi']=copy_roi(d.ask,d.payout)
    d['settled']=d.ts+d.hours_before.clip(lower=0)*3600+4*3600;d['sport']=d.title.str.split().str[0];d=d.reset_index(drop=True)
    W=weeks_for(d);res=[]
    hist=d if favs_in_score else d[d.sector!='nba ml fav']
    if skip_score:hist=hist[hist.hours_before>=.25]
    bets=d[(d.hours_before>=.25)&(d.sector!='nba ml fav')]
    if order=='game first':bets=bets.sort_values('ts',kind='stable').drop_duplicates('event')
    for o in range(7):
        got=[]
        for w in range(len(W)):
            t=int(W[0].timestamp())+(o+7*w)*DAY
            h=hist[(hist.settled<t)&(hist.ts>=t-120*DAY)].groupby(['trader','sport']).roi.agg(['size','mean'])
            h=h[(h['size']>=50)&(h['mean']>.05)];h['s']=h['mean']*h['size']/(h['size']+100);p=h.nlargest(5,'s').index
            b=bets[(bets.ts>=t)&(bets.ts<t+7*DAY)];b=b[pd.MultiIndex.from_frame(b[['trader','sport']]).isin(p)];got.append(b.assign(w=w))
        b=pd.concat(got).sort_values('ts',kind='stable').drop_duplicates('event');c=(b.roi*15).cumsum()
        res.append((b.roi.sum(),len(b),(c-c.cummax()).min(),b[b.w<26].roi.mean(),b[b.w>=26].roi.mean()))
    r=np.array(res);return f"{r[:,0].sum()/r[:,1].sum()*100:+.1f}% n={r[:,1].mean():.0f} dd={r[:,2].mean():.0f} Mon dd={r[0,2]:.0f} Mon={r[0,0]/r[0,1]*100:+.1f} halves {np.mean(r[:,3])*100:+.1f}/{np.mean(r[:,4])*100:+.1f} days {[float(round(x*100,1)) for x in r[:,0]/r[:,1]]}"

def limits(b, stake=15, stop=150, day_usd=450, open_usd=900):
    """Which bets (rows in time order) the real account limits let through, and the most bets open at once."""
    keep, live, day, pnl, n, peak = [], [], None, 0., 0, 0
    for ts, end, roi in zip(b.ts.values, b.settled.values, b.roi.values):
        if ts // DAY != day: day, pnl, n = ts // DAY, 0., 0
        while live and live[0][0] <= ts:
            e, x = heapq.heappop(live)
            if e // DAY == day: pnl += x * stake
        ok = pnl > -stop and (n + 1) * stake <= day_usd and (len(live) + 1) * stake <= open_usd
        keep.append(ok)
        if ok: n += 1; heapq.heappush(live, (end, roi)); peak = max(peak, len(live))
    return np.array(keep, bool), peak


def per_sport(path=DATA, stake=15):
    """Top N traders inside each sport (N fixed before looking) next to the live rule, on `path`. Same 120d, 50+, >5% bar,
    flat stake after the real account limits. A wide file (n120 column) also gets the live cap on entries per trader."""
    d = read_copies(path); d = d.assign(ask=d.us_ask30); d = d[gate(d)].copy()
    d["roi"] = copy_roi(d.ask, d.payout)
    d["settled"] = d.ts + d.hours_before.clip(lower=0) * 3600 + 4 * 3600
    d["sport"] = d.title.str.split().str[0]; d["pair"] = d.trader + "|" + d.sport
    W = weeks_for(d); d = d.sort_values("ts", kind="stable").reset_index(drop=True)
    bets = d[(d.hours_before >= .25) & (d.sector != "nba ml fav")]; at = bets.ts.values
    picks = {}
    for o in range(7):
        for w in range(len(W)):
            t = int(W[0].timestamp()) + (o + 7 * w) * DAY
            h = d[(d.settled < t) & (d.ts >= t - 120 * DAY)]
            if "n120" in h: h = h[h.trader.map(h.groupby("trader").n120.last()) <= PAIR_MAX_ENTRIES]
            def score(h, col, bar):
                h = h.groupby(col).roi.agg(["size", "mean"]); h = h[(h["size"] >= 50) & (h["mean"] > bar)]
                return (h["mean"] * h["size"] / (h["size"] + 100)).sort_values(ascending=False)
            picks[o, w] = t, score(h, "pair", .05), score(h[h.ts >= t - 60 * DAY], "trader", .1)
    out = []
    for name, n in [("old live rule", "trader"), ("top 5 overall", None)] + [(f"top {k} per sport", k) for k in (1, 2, 3, 5, 10)]:
        rs, wk, cheap = [], np.zeros((7, len(W), 2)), []
        for o in range(7):
            got, last, swaps, held = [], None, 0, 0
            for w in range(len(W)):
                t, s, live = picks[o, w]
                p = set(live.index[:5] if n == "trader" else s.index[:5] if n is None else s.groupby(s.index.str.split("|").str[1]).head(n).index)
                if last is not None: swaps += len(p - last)
                last = p; held += len(p)
                b = bets.iloc[np.searchsorted(at, t):np.searchsorted(at, t + 7 * DAY)]
                got.append(b[(b.trader if n == "trader" else b.pair).isin(p)].assign(w=w))
            b = pd.concat(got).drop_duplicates("event"); keep, peak = limits(b, stake); b = b[keep]
            cheap.append(b[["ask", "roi"]])
            for i, g in b.groupby("w"): wk[o, i] = g.roi.sum(), len(g)
            c = (b.sort_values("settled").roi * stake).cumsum()
            rs.append((c.iloc[-1], (c - c.cummax().clip(lower=0)).min(), 1 - keep.mean(), swaps / len(W), held / len(W), peak * stake))
        tot = wk.sum(0); m = len(W) // 2; ix = np.random.default_rng(0).integers(0, len(W), (2000, len(W)))
        bs = tot[ix].sum(1); lo, hi = np.percentile(bs[:, 0] / bs[:, 1], [5, 95]) * 100; r = np.array(rs).mean(0)
        a = pd.concat(cheap); lowp = a.ask < .30  # split asked for before the wide data was seen
        roi = lambda x: x[:, 0].sum() / x[:, 1].sum() * 100
        out.append(f"{name:16s} {roi(tot):+.1f}% [{lo:+.1f},{hi:+.1f}] halves {roi(tot[:m]):+.1f}/{roi(tot[m:]):+.1f} bets {tot[:, 1].sum() / 7:.0f} "
                   f"pnl ${r[0]:+.0f} drop ${r[1]:.0f} blocked {r[2]:.1%} pairs {r[4]:.1f} new/wk {r[3]:.1f} peak open ${r[5]:.0f}"
                   f" | under 30c {a.roi[lowp].mean() * 100:+.1f}% on {lowp.sum() / 7:.0f}, 30c+ {a.roi[~lowp].mean() * 100:+.1f}%")
    return out


from concurrent.futures import ProcessPoolExecutor
V={'as reported':{},'favs out of scoring':dict(favs_in_score=False),'last-15-min out of scoring':dict(skip_score=True),'both out':dict(favs_in_score=False,skip_score=True),'no postponed filter':dict(postponed=False),'game dedupe before picking':dict(order='game first')}
def f(k):return k,run(**V[k])
if __name__=='__main__' and sys.argv[1:2]==['sport']:  # python -m backtest.pairs_long_record sport [file]
    print('\n'.join(per_sport(*sys.argv[2:3])))
elif __name__=='__main__':
    with ProcessPoolExecutor(4) as x:
        for k,v in x.map(f,V):print(f'{k:28s}',v)
