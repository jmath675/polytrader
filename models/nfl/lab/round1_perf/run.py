import sys; sys.path.insert(0,'/home/user/lab')
import pandas as pd, numpy as np
from evaluate import test_rule, G
cols=['game_id','posteam','defteam','epa','success','fumble','fumble_lost','field_goal_attempt','field_goal_result','kick_distance','play_type']
P=pd.concat([pd.read_parquet(f'/home/user/nfl/raw/pbp_{y}.parquet',columns=cols).assign(season=y) for y in range(2012,2027)])
P=P[P.posteam.notna()&P.game_id.isin(G.game_id)]
sc=P[P.play_type.isin(['pass','run'])]
o=sc.groupby(['game_id','posteam']).agg(epa=('epa','sum'),n=('epa','size'),sr=('success','mean'),fum=('fumble','sum'),fl=('fumble_lost','sum'),season=('season','first')).reset_index()
fg=P[P.field_goal_attempt==1].copy(); fg['made']=(fg.field_goal_result=='made').astype(float)
tr=fg[fg.season<=2013]; fg['b']=(fg.kick_distance//5).clip(upper=12)
pb=fg[fg.season<=2013].groupby('b').made.mean(); fg['exp']=fg.b.map(pb); fg['luck']=fg.made-fg.exp
f=fg.groupby(['game_id','posteam']).luck.sum().rename('fgl').reset_index()
o=o.merge(f,how='left',on=['game_id','posteam']); o['fgl']=o.fgl.fillna(0)
o['epp']=o.epa/o.n
# rows per game x team
g=G[['game_id','season','gameday','home_team','away_team','home_score','away_score']]
h=g.assign(team=g.home_team,opp=g.away_team,pf=g.home_score,pa=g.away_score,home=1)
a=g.assign(team=g.away_team,opp=g.home_team,pf=g.away_score,pa=g.home_score,home=0)
T=pd.concat([h,a])[['game_id','season','gameday','team','opp','pf','pa','home']]
T=T.merge(o.rename(columns={'posteam':'team'}).drop(columns='season'),how='left',on=['game_id','team'])
d=o.rename(columns={'posteam':'opp','epa':'epa_a','n':'n_a','sr':'sr_a','fum':'fum_a','fl':'fl_a','fgl':'fgl_a','epp':'epp_a'}).drop(columns='season')
T=T.merge(d,how='left',on=['game_id','opp'])
# 1 fumble luck (good=positive)
T['fumluck']=(0.5*T.fum-T.fl)+(T.fl_a-0.5*T.fum_a)
# 2 one-score
m=T.pf-T.pa; T['os']=np.where(m.abs()<=8,np.sign(m),0)
# 3 finishing: points vs epa
tr=T[T.season<=2013].dropna(subset=['epa'])
b3=np.polyfit(tr.epa,tr.pf,1); T['fin']=(T.pf-np.polyval(b3,T.epa))-(T.pa-np.polyval(b3,T.epa_a))
# 4 explosive dependence: epa/play resid vs sr
b4=np.polyfit(tr.sr,tr.epp,1) if False else np.polyfit(tr.sr,tr.epa/tr.n,1)
T['expl']=(T.epp-np.polyval(b4,T.sr))-(T.epp_a-np.polyval(b4,T.sr_a))
# 5 FG luck: own minus opp kicks
T['fgnet']=T.fgl-T.fgl_a
T=T.sort_values(['team','gameday'])
feats={}
def roll(c,w,mp=5):
    return T.groupby('team')[c].transform(lambda s:s.shift().rolling(w,min_periods=mp).sum() if c in('os','fgnet','fumluck') else s.shift().rolling(w,min_periods=mp).mean())
T['f1']=roll('fumluck',16);T['f2']=roll('os',16);T['f3']=roll('fin',10);T['f4']=roll('expl',10);T['f5']=roll('fgnet',16)
names={'f1':'fumble_luck','f2':'onescore_record','f3':'finishing_vs_epa','f4':'explosive_dep','f5':'fg_luck'}
Gi=G.set_index('game_id'); rows=[]
for c,nm in names.items():
    x=T.set_index(['game_id','home'])[c].unstack()
    D=(x[1]-x[0]).reindex(G.game_id).values; D=pd.Series(D,index=G.index)
    ats=G.result-G.spread_line
    dm=(G.season>=2014)&(G.season<=2020); hm=G.season>=2021
    sd=D[dm].std()
    r={}
    for lab,m_ in(('disc',dm),('hold',hm)):
        k=m_&D.notna()&ats.notna(); r[f'corr_{lab}']=round(np.corrcoef(D[k],ats[k])[0,1],3); r[f'corrn_{lab}']=int(k.sum())
    # theory: fade (regression) => bet against high feature; for explosive_dep also fade
    for t in (0.5,1.0,1.5):
        sig=-np.sign(D)*(D.abs()>t*sd)
        o_=test_rule(f'{nm}_fade_{t}sd',sig.fillna(0),verbose=False); o_.update(r); rows.append(o_)
R=pd.DataFrame(rows); R.to_csv('results.csv',index=False)
pd.set_option('display.width',250)
print(R[['rule','disc_n','disc_win','hold_n','hold_win','pm_T3d_n','pm_T3d_win','corr_disc','corr_hold','corrn_hold','promising']].to_string(index=False))
