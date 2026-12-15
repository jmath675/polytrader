import sys; sys.path.insert(0,'/home/user/lab')
import numpy as np, pandas as pd
from math import erf,sqrt
from evaluate import test_rule, test_total_rule, G
P=pd.read_csv('/home/user/lab/pm_snapshots.csv')
rows=[]
def add(o,theory): o['theory']=theory; rows.append(o)
def R(n,s,t): add(test_rule(n,s,verbose=False),t)
def T(n,s,t): add(test_total_rule(n,s,verbose=False),t)
def man(name,sig,line,res,dm,hm,theory):
    sig=pd.Series(sig,index=G.index).fillna(0)
    def w(m):
        mm=m&(sig!=0)&line.notna()&res.notna(); r=((res-line)*sig)[mm]; r=r[r!=0]; return len(r),round((r>0).mean(),3) if len(r) else np.nan
    a=w(dm);b=w(hm)
    rows.append(dict(rule=name,theory=theory,disc_n=a[0],disc_win=a[1],hold_n=b[0],hold_win=b[1],promising=bool(a[1]>.53 and b[1]>.524 and b[0]>=100)))
s=G.spread_line; ab=s.abs(); fav=np.sign(s) # +1 home fav
# 1 key numbers: bet favorite / dog
for v in [1,1.5,2.5,3,3.5,6,6.5,7,7.5,10]:
    m=(ab==v)
    R(f'close={v}: fav',np.where(m,fav,0),'1key'); R(f'close={v}: dog',np.where(m,-fav,0),'1key')
for lo,hi in [(0,2.5),(3,3.5),(6,7.5),(9.5,10.5)]:
    m=(ab>=lo)&(ab<=hi)
    R(f'|close| {lo}-{hi}: dog',np.where(m,-fav,0),'1key')
# 2 line moves (open exists)
o=G.open; mv=s-o  # + = moved toward home
dm=(G.season<=2016)&(G.season>=2014); hm=G.season>=2023
def mrule(nm,m,sgn): man(nm,np.where(m,sgn,0),s,G.result,dm,hm,'2move')
for th in [1,2,3]:
    big=mv.abs()>=th; d=np.sign(mv)
    mrule(f'move>={th} follow',big,d); mrule(f'move>={th} fade',big,-d)
# reverse line move: needs public % -> not available; proxy: move through key
for k in [3,7]:
    thr=(o.abs()<k)&(s.abs()>=k)   # moved onto/through
    thr2=(o.abs()>k)&(s.abs()<=k)
    d=np.sign(mv)
    mrule(f'move through {k} (to fav side) follow',thr,d); mrule(f'move through {k} fade',thr,-d)
    mrule(f'move off {k} follow',thr2,d); mrule(f'move off {k} fade',thr2,-d)
# 3 polymarket
pv=P.pivot_table(index='game_id',columns='snapshot',values='home_spread')
gid=G.game_id
e=gid.map(pv['T-7d']); l1=gid.map(pv['T-1d']); last=gid.map(pv['last']); c=gid.map(pv['T-3d'])
mvp=l1-e  # home spread more positive = toward home? home_spread + = home favored
pm_m=G.season>=2025
for th in [0.5,1,1.5]:
    big=mvp.abs()>=th; d=np.sign(mvp)
    for nm,sg in (('with',d),('against',-d)):
        for ln,lab in ((last,'last'),(G.spread_line,'close')):
            man(f'PM T-7d->T-1d move>={th} {nm} vs {lab}',np.where(big,sg,0),ln,G.result,pm_m&(G.season==2025),pm_m&(G.season==2026),'3pm(disc=2025,hold=2026)')
# 4 weather
out=G.roof.isin(['outdoors','open'])|G.roof.isna()
for nm,m in [('wind>=15',(G.wind>=15)&out),('wind>=20',(G.wind>=20)&out),('temp<25',(G.temp<25)&out),('temp<32',(G.temp<32)&out),('wind>=15|temp<25',((G.wind>=15)|(G.temp<25))&out)]:
    T(nm+' under',np.where(m,-1,0),'4wx'); T(nm+' over',np.where(m,1,0),'4wx')
# 5 rest
rd=G.home_rest-G.away_rest
for nm,m,sg in [('rest diff>=3 home',rd>=3,1),('rest diff<=-3 away',rd<=-3,-1),('rest diff>=3 fade home',rd>=3,-1),('rest diff<=-3 fade away',rd<=-3,1),
 ('Thu home',G.weekday=='Thursday',1),('Thu away',G.weekday=='Thursday',-1),('Thu fav',G.weekday=='Thursday',fav),('Thu dog',G.weekday=='Thursday',-fav)]:
    R(nm,np.where(m,sg,0),'5rest')
T('Thu under',np.where(G.weekday=='Thursday',-1,0),'5rest'); T('Thu over',np.where(G.weekday=='Thursday',1,0),'5rest')
# off Monday night: team played Monday previous week -> short rest (rest<=6 and last game Mon)
g=G.sort_values('gameday'); mon={}
for r in g.itertuples():
    mon[(r.season,r.week,r.home_team)]=r.weekday=='Monday'; mon[(r.season,r.week,r.away_team)]=r.weekday=='Monday'
hom=np.array([mon.get((r.season,r.week-1,r.home_team),False) for r in G.itertuples()]); awm=np.array([mon.get((r.season,r.week-1,r.away_team),False) for r in G.itertuples()])
R('home off MNF',np.where(hom&~awm,1,0),'5rest'); R('away off MNF',np.where(awm&~hom,-1,0),'5rest')
R('fade home off MNF',np.where(hom&~awm,-1,0),'5rest'); R('fade away off MNF',np.where(awm&~hom,1,0),'5rest')
# 6 ML vs spread
def imp(ml): return np.where(ml<0,-ml/(-ml+100),100/(ml+100))
ph=imp(G.home_moneyline); pa=imp(G.away_moneyline); pml=ph/(ph+pa)
psp=s.map(lambda x:0.5*(1+erf(x/13.5/sqrt(2))) if x==x else np.nan)
dif=pml-psp  # >0 ML likes home more
for th in [0,0.01,0.02,0.03]:
    R(f'ML-spread diff>{th}: side ML favors',np.where(dif.abs()>th,np.sign(dif),0),'6ml'); R(f'ML-spread diff>{th}: fade',np.where(dif.abs()>th,-np.sign(dif),0),'6ml')
# 7 model total
dt=G.pred_total-G.total_line
for th in [1,2,3,4]:
    T(f'model total |diff|>={th} follow',np.where(dt.abs()>=th,np.sign(dt),0),'7mt'); T(f'model total |diff|>={th} fade',np.where(dt.abs()>=th,-np.sign(dt),0),'7mt')
    T(f'model total under only diff<=-{th}',np.where(dt<=-th,-1,0),'7mt'); T(f'model total over only diff>={th}',np.where(dt>=th,1,0),'7mt')
df=pd.DataFrame(rows); df.to_csv('results.csv',index=False)
pd.set_option('display.width',250,'display.max_rows',500)
c=['rule','disc_n','disc_win','hold_n','hold_win','promising']
print(len(df),'rules'); print(df[(df.disc_win>.525)&(df.hold_win>.515)&(df.hold_n>=30)][c+['theory']].to_string())
