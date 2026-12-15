import sys,glob; sys.path.insert(0,'/home/user/lab')
import pandas as pd,numpy as np
from evaluate import test_rule,G
S='/home/user/lab/snaps/'
pl=pd.read_csv(S+'players.csv',usecols=['gsis_id','pfr_id']).dropna().drop_duplicates('pfr_id')
sn=pd.concat([pd.read_csv(S+f's{y}.csv') for y in range(2013,2027)])
sn=sn[sn.game_type=='REG'].merge(pl,left_on='pfr_player_id',right_on='pfr_id',how='left').dropna(subset=['gsis_id'])
sn['sh']=sn[['offense_pct','defense_pct']].max(axis=1)
sn=sn.sort_values(['gsis_id','season','week'])
# prior share: mean of previous 4 appearances (shifted)
sn['prior']=sn.groupby('gsis_id').sh.transform(lambda s:s.shift(1).rolling(4,min_periods=1).mean())
# last played (season,week) before this row
sn['t']=sn.season*100+sn.week
sn['prev_t']=sn.groupby('gsis_id').t.shift(1)
prior=sn[['gsis_id','season','week','prior']]
inj=pd.concat([pd.read_csv(f) for f in sorted(glob.glob('/home/user/nfl/raw/inj_*.csv'))])
inj=inj[(inj.game_type=='REG')&inj.report_status.isin(['Out','Doubtful','Questionable'])]
inj=inj.drop_duplicates(['season','week','team','gsis_id'])
# latest prior share for player as of (season,week): merge_asof on t
sn['t']=sn.season*100+sn.week
inj['t']=inj.season*100+inj.week
inj=inj.sort_values('t')
snp=sn[['gsis_id','t','sh','prior']].copy()
# share known before week t: use mean of last 4 including rows with t<inj.t -> row.t < inj.t; recompute 'rolling incl current' 
snp['roll']=snp.groupby('gsis_id').sh.transform(lambda s:s.rolling(4,min_periods=1).mean())
snp=snp.sort_values('t'); snp['t1']=snp.t+1
inj=pd.merge_asof(inj,snp[['gsis_id','t1','roll']].rename(columns={'t1':'t'}),on='t',by='gsis_id',direction='backward',allow_exact_matches=False)
inj['roll']=inj.roll.fillna(0)/100 if inj.roll.max()>1.5 else inj.roll.fillna(0)
grp={'T':'OL','G':'OL','C':'OL','OL':'OL','OT':'OL','OG':'OL','WR':'WRTE','TE':'WRTE','RB':'RB','FB':'RB','HB':'RB','DE':'DL','DT':'DL','NT':'DL','DL':'DL','OLB':'DL','LB':'LB','ILB':'LB','MLB':'LB','CB':'DB','S':'DB','FS':'DB','SS':'DB','DB':'DB'}
inj['g']=inj.position.map(grp)
inj=inj[inj.g.notna()]
# team name fix
tm={'LA':'LAR','STL':'LAR','SD':'LAC','OAK':'LV','LV':'LV'}
inj['team']=inj.team.replace(tm); 
od=inj[inj.report_status.isin(['Out','Doubtful'])]
mv=od.pivot_table(index=['season','week','team'],columns='g',values='roll',aggfunc='sum',fill_value=0)
mv['ALL']=mv.sum(axis=1)
nout=od[od.roll>=.5].groupby(['season','week','team','g']).size().unstack(fill_value=0).add_prefix('n_')
q=inj[inj.report_status=='Questionable'].groupby(['season','week','team']).roll.agg(q='size',qv='sum')
# returners: Out in each of previous 2 weeks, not Out/Doubtful now
o=inj[inj.report_status=='Out'][['season','week','team','gsis_id','roll']].copy()
cur=inj[['season','week','team','gsis_id','report_status','roll']]
o1=o.assign(week=o.week+1)[['season','week','team','gsis_id']].assign(p1=1)
o2=o.assign(week=o.week+2)[['season','week','team','gsis_id']].assign(p2=1)
r=cur.merge(o1,how='inner').merge(o2,how='inner'); r=r[r.report_status=='Questionable']
ret=r.groupby(['season','week','team']).roll.sum().rename('ret')
def side(t): 
    d=G[['season','week',t+'_team']].rename(columns={t+'_team':'team'}).copy()
    d['team']=d.team.replace(tm)
    d=d.join(mv,on=['season','week','team']).join(nout,on=['season','week','team']).join(q,on=['season','week','team']).join(ret,on=['season','week','team'])
    return d.drop(columns=['season','week','team']).fillna(0)
H,A=side('home'),side('away'); H.columns=['h_'+c for c in H.columns]; A.columns=['a_'+c for c in A.columns]
F=pd.concat([H,A],axis=1); F=F.reindex(columns=sorted(F.columns))
reg=(G.game_type=='REG')&(G.season>=2013)
F.to_csv('features.csv',index=False)
res=[]
def T(n,s): res.append(test_rule(n,np.where(reg,s,0),verbose=False))
def d(g): return F['a_'+g]-F['h_'+g]  # positive = away more missing -> bet home
for g in ['OL','WRTE','RB','DL','LB','DB','ALL']:
    x=d(g)
    for th in [.5,1,1.5]:
        T(f'missing {g} diff>={th}: bet healthier side',np.sign(x)*(x.abs()>=th))
        T(f'missing {g} diff>={th}: REVERSE (fade)',-np.sign(x)*(x.abs()>=th))
# 2 questionable
xq=F.a_q-F.h_q
for th in [2,3,4]:
    T(f'many Q diff>={th}: bet fewer-Q side',np.sign(xq)*(xq.abs()>=th))
    T(f'many Q diff>={th}: fade',-np.sign(xq)*(xq.abs()>=th))
xqv=F.a_qv-F.h_qv
for th in [.5,1,2]:
    T(f'Q-value diff>={th}: bet healthier',np.sign(xqv)*(xqv.abs()>=th))
    T(f'Q-value diff>={th}: fade',-np.sign(xqv)*(xqv.abs()>=th))
# cluster
for g,k in [('OL',2),('OL',3),('DB',2),('DB',3),('DL',2),('WRTE',2)]:
    c='n_'+g; ha=F['h_'+c]>=k; aa=F['a_'+c]>=k; s=np.where(ha&~aa,-1,np.where(aa&~ha,1,0))
    T(f'cluster {g}>={k} starters out: bet against',s); T(f'cluster {g}>={k} starters out: fade',-s)
# return
xr=F.h_ret-F.a_ret
for th in [.3,.6]:
    T(f'returner value diff>={th}: bet returner team',np.sign(xr)*(xr.abs()>=th))
    T(f'returner value diff>={th}: fade',-np.sign(xr)*(xr.abs()>=th))
# model combo
gap=G.pred_margin-G.spread_line
for g in ['ALL','OL','DB']:
    for k in [1,2]:
        for w in [1.0,2.0]:
            adj=G.pred_margin+w*d(g)*0.5-G.spread_line
            T(f'model adj by miss {g} w{w} gap>={k}',np.sign(adj)*(adj.abs()>=k))
    # model agrees with availability
    x=d(g); T(f'model side & avail agree {g}>=.5',np.where((np.sign(gap)==np.sign(x))&(x.abs()>=.5)&(gap.abs()>=1),np.sign(gap),0))
R=pd.DataFrame(res); R.to_csv('results.csv',index=False)
print(len(R),'rules; promising:',R.promising.sum())
print(R[R.promising|((R.disc_win>.53)&(R.hold_win>.52))][['rule','disc_n','disc_win','hold_n','hold_win','pm_T3d_n','pm_T3d_win']].to_string())
print(R.sort_values('hold_win',ascending=False).head(4)[['rule','disc_win','hold_n','hold_win']].to_string())
print(F.describe().T[['mean','max']].head(8))
