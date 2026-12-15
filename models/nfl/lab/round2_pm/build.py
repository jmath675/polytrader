import pandas as pd, numpy as np
D='/mnt/project-files/polymarket/models/nfl/inweek/'
m=pd.read_csv(D+'nfl_pm_markets.csv');p=pd.read_csv(D+'nfl_pm_prices.csv.gz')
m=m[m.result.notna()&m.market_id.notna()].copy()
m['ko']=(pd.to_datetime(m.kickoff_utc)-pd.Timestamp('1970-01-01'))//pd.Timedelta('1s')
p=p[p.market_id.isin(m.market_id)].sort_values('t')
out=[]
for lab,hrs in [('h1',1),('h6',6),('h24',24),('h0',0.05)]:
    q=m[['market_id','ko']].copy();q['tt']=q.ko-int(hrs*3600);q=q.sort_values('tt')
    r=pd.merge_asof(q,p[['market_id','t','p']].rename(columns={'t':'t_'+lab,'p':'p_'+lab}),left_on='tt',right_on='t_'+lab,by='market_id',direction='backward',tolerance=7200)
    r['age_'+lab]=r.tt-r['t_'+lab]
    out.append(r.drop(columns=['ko','tt']).set_index('market_id'))
# time since last price change at h1
last=p.merge(m[['market_id','ko']],on='market_id');last=last[last.t<=last.ko-3600]
last['chg']=last.groupby('market_id').p.diff().fillna(1)!=0
lc=last[last.chg].groupby('market_id').t.max().rename('t_lastchg')
M=m.set_index('market_id').join(out).join(lc)
M['stale_h']=(M.ko-3600-M.t_lastchg)/3600
M.reset_index().to_pickle('M.pkl')
print(M.p_h1.notna().groupby(M.season).mean(),M.p_h6.notna().groupby(M.season).mean())
