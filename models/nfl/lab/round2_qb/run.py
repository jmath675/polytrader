import sys; sys.path.insert(0,'/home/user/lab')
import numpy as np, pandas as pd
from evaluate import test_rule, G
G=G.copy(); G['gd']=pd.to_datetime(G.gameday)
C={'ARI':(33.5,-112.3),'ATL':(33.8,-84.4),'BAL':(39.3,-76.6),'BUF':(42.8,-78.8),'CAR':(35.2,-80.9),'CHI':(41.9,-87.6),'CIN':(39.1,-84.5),'CLE':(41.5,-81.7),'DAL':(32.7,-97.1),'DEN':(39.7,-105.0),'DET':(42.3,-83.0),'GB':(44.5,-88.1),'HOU':(29.7,-95.4),'IND':(39.8,-86.2),'JAX':(30.3,-81.6),'KC':(39.1,-94.5),'LA':(33.95,-118.3),'STL':(38.6,-90.2),'LAC':(33.95,-118.3),'SD':(32.8,-117.1),'LV':(36.1,-115.2),'OAK':(37.75,-122.2),'MIA':(25.96,-80.2),'MIN':(45.0,-93.3),'NE':(42.1,-71.3),'NO':(30.0,-90.1),'NYG':(40.8,-74.1),'NYJ':(40.8,-74.1),'PHI':(39.9,-75.2),'PIT':(40.4,-80.0),'SEA':(47.6,-122.3),'SF':(37.4,-122.0),'TB':(27.98,-82.5),'TEN':(36.2,-86.8),'WAS':(38.9,-76.9)}
def hav(a,b):
    la1,lo1,la2,lo2=map(np.radians,(*a,*b));d=np.sin((la2-la1)/2)**2+np.cos(la1)*np.cos(la2)*np.sin((lo2-lo1)/2)**2
    return 3959*2*np.arcsin(np.sqrt(d))
intl=G.stadium_id.str[:3].isin(['LON','MEX','GER','FRA','MAD','BRA','SAO','DUB'])|G.stadium_id.isin(['MEX00'])
G['intl']=intl&(G.location!='Home')
G['prime']=(G.gametime>='19:00')|(G.weekday.isin(['Thursday','Monday']))
rows=[]
for s,h in (('home',1),('away',0)):
    o='away' if h else 'home'
    d=pd.DataFrame({'gi':G.index,'team':G[f'{s}_team'],'opp':G[f'{o}_team'],'home':h,'gd':G.gd,'season':G.season,'expq':G[f'{s}_qb_exp'],'actq':G[f'{s}_qb_id'],'ot':G.overtime,'div':G.div_game,'prime':G.prime,'intl':G.intl,'rest':G[f'{s}_rest'],'hometeam':G.home_team,'wd':G.weekday,'reg':G.game_type=='REG'})
    rows.append(d)
T=pd.concat(rows).sort_values(['team','gd']).reset_index(drop=True)
g=T.groupby('team')
T['pa']=g.actq.shift(1); T['pa2']=g.actq.shift(2); T['pot']=g.ot.shift(1); T['pintl']=g.intl.shift(1)
T['pseason']=g.season.shift(1); T['phome']=g.home.shift(1); T['phome2']=g.home.shift(2); T['pgd']=g.gd.shift(1)
T['ndiv']=g['div'].shift(-1); T['nprime']=g.prime.shift(-1); T['nintl']=g.intl.shift(-1); T['nsea']=g.season.shift(-1)
T['pdiv']=g['div'].shift(1); T['pprime']=g.prime.shift(1)
# prior starts of QB (as actual starter, league wide data since 2012) and first season seen
T=T.sort_values('gd'); 
cnt={};first={};ps=[];fs=[]
for q,a,s in zip(T.expq,T.actq,T.season):
    ps.append(cnt.get(q,0)); fs.append(first.get(q,s))
    # update on actual starter only after row processed (approx by row order within same day OK)
# do proper update: iterate again per row
cnt={};first={};ps=[];fs=[]
for q,a,s in zip(T.expq,T.actq,T.season):
    ps.append(cnt.get(q,0)); fs.append(first.get(q,s))
    if isinstance(a,str): cnt[a]=cnt.get(a,0)+1; first.setdefault(a,s)
T['qstarts']=ps; T['qfirst']=fs
# missed games for expected QB: team's last 2 actual starters != expq, but expq had >=8 prior starts for ... team
T=T.sort_values(['team','gd']); g=T.groupby('team')
T['sameszn']=(T.pseason==T.season)
T['chg']=(T.expq!=T.pa)&T.pa.notna()&T.sameszn   # in-season change vs last starter
T['ret']=(T.expq!=T.pa)&(T.expq!=T.pa2)&T.pa.notna()&T.pa2.notna()&(T.qstarts>=8)&T.sameszn
# travel
T['dist']=[hav(C[t],C[h]) if (not i and h in C and t in C) else np.nan for t,h,i in zip(T.team,T.hometeam,T.intl)]
T.loc[T.home==1,'dist']=0
T['prevsite']=g.hometeam.shift(1)
T=T.set_index(['gi','home'],drop=False).sort_index()
T.index.names=['gi_','home_']
def side(col): # returns home-minus-away numeric feature
    a=T[col].unstack().astype(float); return a[1]-a[0]
def both(col): a=T[col].unstack(); return a[1].astype(float),a[0].astype(float)
def sig_from(fh,fa,theory):
    # theory=-1: bet against flagged team. only if exactly one team flagged
    fh=fh.fillna(0).astype(bool);fa=fa.fillna(0).astype(bool)
    s=pd.Series(0.,index=G.index); s[fh&~fa]=-theory*-1*-1 if False else 0
    s[fh&~fa]=theory   # theory=+1 bet flagged team
    s[fa&~fh]=-theory
    return s
ats=G.result-G.spread_line
res=[]
def run(idea,name,fh,fa,theory,cont=None):
    fh=fh.reindex(G.index);fa=fa.reindex(G.index)
    s=sig_from(fh,fa,theory); o=test_rule(f'{idea}|{name}',s,verbose=False)
    x=(fh.fillna(0).astype(float)-fa.fillna(0).astype(float))
    for lab,m in (('disc',(G.season>=2014)&(G.season<=2020)),('hold',G.season>=2021)):
        mm=m&ats.notna(); o[f'corr_{lab}']=round(np.corrcoef(x[mm],ats[mm])[0,1],3) if x[mm].std()>0 else np.nan
        o[f'nflag_{lab}']=int((x[m]!=0).sum())
    o['theory']='bet flagged' if theory>0 else 'bet against flagged'; res.append(o)
    print(o['rule'],o['disc_n'],o['disc_win'],o['hold_n'],o['hold_win'],o['pm_T3d_n'],o['pm_T3d_win'],o['corr_disc'],o['corr_hold'],o['promising'])
def F(col,cond):
    a,b=both(col); return cond(a),cond(b)
def Fd(df): # df of boolean team-level -> home, away
    a=df.unstack(); return a[1],a[0]
# IDEA1 backup QB
bk=T.chg&(T.qstarts<3)  # unknown backup
bk2=T.chg&(T.qstarts>=3)
bk3=T.chg
# restricted: backup & qb value drop - skip
for n,c in (('all backups',T.chg),('unknown backup (<3 prior starts)',T.chg&(T.qstarts<3)),('experienced backup (>=3)',T.chg&(T.qstarts>=3))):
    run('1',n+' fade',*Fd(c),-1)
# IDEA2 returning starter
run('2','returner (missed 2+) fade',*Fd(T.ret),-1)
run('2','returner bet',*Fd(T.ret),+1)
run('2','returner after 3+ missed? (pa,pa2 diff & prior start cnt>=30) fade',*Fd(T.ret&(T.qstarts>=30)),-1)
# IDEA3 rookies
rk=(T.qstarts<4)&(T.qfirst>=2013)&T.expq.notna()
run('3','first4 starts fade',*Fd(rk),-1)
run('3','first4 starts bet',*Fd(rk),+1)
run('3','first4 on road (T.home==0) fade',*Fd(rk&(T.home==0)),-1)
# IDEA4 schedule
T['road3']=(T.home==0)&(T.phome==0)&(T.phome2==0)&T.sameszn
T['sand']=T.pdiv.astype(bool)&T.ndiv.astype(bool)&(T.nsea==T.season)
T['sand']=((T.pdiv==1)|(T.pprime==1))&((T.ndiv==1)|(T.nprime==1))&(T.nsea==T.season)&T.sameszn
T['afterot']=(T.pot==1)&T.sameszn
T['afterintl']=(T.pintl==True)&T.sameszn
T['beforeintl']=(T.nintl==True)&(T.nsea==T.season)
for col,n in (('road3','third straight road fade'),('sand','sandwich fade'),('afterot','after OT fade'),('afterintl','post-international fade'),('beforeintl','pre-international fade')):
    pass
T=T.reindex(pd.MultiIndex.from_arrays([T.index.get_level_values(0),T.index.get_level_values(1)]))
for col,n in (('road3','third straight road fade'),('sand','sandwich fade'),('afterot','after OT fade')):
    run('4',n,*Fd(T[col].fillna(False)),-1)
# IDEA5 travel
thu=(T.wd=='Thursday')&(T.home==0)&(T.dist>=1500)
shortw=(T.rest<=5)&(T.home==0)&(T.dist>=1500)
far=(T.home==0)&(T.dist>=2000)&(T.rest<=7)
run('5','Thu road 1500+mi fade',*Fd(thu),-1)
run('5','rest<=5 road 1500+mi fade',*Fd(shortw),-1)
run('5','road 2000+mi & rest<=7 fade',*Fd(far),-1)
pd.DataFrame(res).to_csv('results.csv',index=False)
# extra: international bonus info
print('intl post n',int(T.afterintl.sum()),'pre',int(T.beforeintl.sum()))
