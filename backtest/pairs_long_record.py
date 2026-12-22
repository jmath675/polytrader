"""Backtest of the live rule (top 5 trader x sport pairs, 120 days, 50+ copies, > 5%, shrunk), one bet a game, averaged over
7 re-pick days, and how much it moves with what counts in the score. python -m backtest.pairs_long_record (~15s)"""
import numpy as np,pandas as pd
from .engine import DATA,DAY,drop_postponed,gate,weeks_for,copy_roi
def run(favs_in_score=True,postponed=True,skip_score=False,step0=None,order='pair first'):
    d=pd.read_csv(DATA)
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
from concurrent.futures import ProcessPoolExecutor
V={'as reported':{},'favs out of scoring':dict(favs_in_score=False),'last-15-min out of scoring':dict(skip_score=True),'both out':dict(favs_in_score=False,skip_score=True),'no postponed filter':dict(postponed=False),'game dedupe before picking':dict(order='game first')}
def f(k):return k,run(**V[k])
if __name__=='__main__':
    with ProcessPoolExecutor(4) as x:
        for k,v in x.map(f,V):print(f'{k:28s}',v)
