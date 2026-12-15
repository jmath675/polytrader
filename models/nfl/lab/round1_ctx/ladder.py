import sys; sys.path.insert(0,'/home/user/lab')
import numpy as np, pandas as pd
from statistics import NormalDist
class norm:
    ppf=staticmethod(np.vectorize(NormalDist().inv_cdf))
from evaluate import test_rule, G
M='/mnt/project-files/polymarket/models/nfl/inweek/'
m=pd.read_csv(M+'nfl_pm_markets.csv'); p=pd.read_csv(M+'nfl_pm_prices.csv.gz')
m['ko']=(pd.to_datetime(m.kickoff_utc)-pd.Timestamp('1970-01-01')).dt.total_seconds().astype('int64')
p=p.merge(m[['market_id','ko']],on='market_id'); 
def price_at(h):
    q=p[p.t<=p.ko-h*3600].sort_values('t').groupby('market_id').tail(1)
    q=q[q.t>=q.ko-h*3600-48*3600]
    return q.set_index('market_id').p
fee=lambda x:0.0695*x*(1-x)
out=[]
for h in(3,24):
    pr=price_at(h); d=m.set_index('market_id').join(pr.rename('px'),how='inner')
    d=d[d.closed&d.team_final_price.isin([0,1])&(d.px>0.02)&(d.px<0.98)&d.result.notna()].copy()
    d['yes']=d.team_final_price
    d['ev_yes']=(d.yes-d.px-fee(d.px))*100; d['ev_no']=((1-d.yes)-(1-d.px)-fee(1-d.px))*100
    d['bin']=pd.cut(d.px,[0,.15,.3,.45,.55,.7,.85,1])
    print('T-%dh'%h,len(d))
    for s,dd in d.groupby('season'):
        print(s);print(dd.groupby('bin',observed=True).agg(n=('yes','size'),px=('px','mean'),win=('yes','mean'),ev_yes=('ev_yes','mean'),ev_no=('ev_no','mean')).round(3).to_string())
    if h==3:
        # variants (pre-reg): V1 buy NO when px<0.2 ; V2 buy YES when px>0.8 ; V3 buy NO when px<0.3
        for nm,mask,col in(('LAD1 NO when px<0.20',d.px<.2,'ev_no'),('LAD2 YES when px>0.80',d.px>.8,'ev_yes'),('LAD3 NO when px<0.30',d.px<.3,'ev_no')):
            for s in(2025,2026):
                x=d[mask&(d.season==s)]; se=x[col].std()/np.sqrt(len(x))
                print(nm,s,'n',len(x),'ev_c',round(x[col].mean(),2),'se',round(se,2))
                out.append(dict(rule=nm,season=s,n=len(x),ev_cents=round(x[col].mean(),2),se=round(se,2)))
        # ladder centre / sigma per game
        d['ht']=d.home_thresh; d['PH']=np.where(d.team_is_home,d.px,1-d.px)  # P(H margin > ht)
        rows=[]
        for gid,gg in d.groupby('game_id'):
            gg=gg[(gg.PH>.03)&(gg.PH<.97)]
            if len(gg)<4 or gg.ht.nunique()<4: continue
            z=norm.ppf(gg.PH); b,a=np.polyfit(gg.ht,z,1)  # z=a+b*t ; z=(mu-t)/s => b=-1/s, a=mu/s
            if b>=0: continue
            rows.append(dict(game_id=gid,mu=-a/b*-1 if False else a/(-b),sig=-1/b,nl=len(gg)))
        L=pd.DataFrame(rows).merge(G[['game_id','season','spread_line','result','total_line']],on='game_id')
        L['gap']=L.mu-L.spread_line; L['ats']=L.result-L.spread_line; L['sigc']=L.sig-L.sig.median()
        print('ladder games',len(L),'median sig',L.sig.median().round(2),'mean gap',L.gap.mean().round(2))
        for s,x in L.groupby('season'):
            print(s,len(x),'corr(gap,ats)',round(x.gap.corr(x.ats),3),'corr(sig,|res-sp|)',round(x.sig.corr((x.result-x.spread_line).abs()),3),'sig',x.sig.mean().round(2),'actual sd',(x.ats).std().round(2))
        L['sig_rule']=0
        for nm,th in(('LAD4 ladder centre gap>=0.5 follow',.5),('LAD5 gap>=1.0 follow',1.0),('LAD6 gap>=0.5 fade',-.5)):
            sg=np.where(L.gap>=abs(th),1,np.where(L.gap<=-abs(th),-1,0))*(1 if th>0 else -1)
            S=pd.Series(0,index=G.index); S[G.set_index('game_id').index.get_indexer(L.game_id)]=sg
            r=test_rule(nm,S,verbose=False)
            for s,x in L.assign(sg=sg).groupby('season'):
                k=x[x.sg!=0]; w=((k.ats*k.sg)>0).sum(); n=((k.ats*k.sg)!=0).sum()
                print(nm,s,'n',n,'win',round(w/max(n,1),3)); out.append(dict(rule=nm,season=s,n=int(n),win=round(w/max(n,1),3)))
        L.to_csv('ladder_fit.csv',index=False)
pd.DataFrame(out).to_csv('results_ladder.csv',index=False)
