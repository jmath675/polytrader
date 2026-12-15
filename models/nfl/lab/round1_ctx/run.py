import sys; sys.path.insert(0,'/home/user/lab')
import numpy as np, pandas as pd
from evaluate import test_rule, test_total_rule, G
G=G.copy(); G['ats']=G.result-G.spread_line; G['tm']=G.total-G.total_line
G=G.sort_values('gameday').reset_index(drop=True) if False else G
R=[]
def cor(name,f,y):
    out={}
    for lab,m in(('disc',(G.season>=2014)&(G.season<=2020)),('hold',G.season>=2021)):
        k=m&f.notna()&(f!=0)&y.notna()
        out[lab+'_corr']=round(float(np.corrcoef(f[k],y[k])[0,1]),3) if k.sum()>10 else None; out[lab+'_cn']=int(k.sum())
    return out
def rec(name,sig,f,kind='ats'):
    sig=pd.Series(sig,index=G.index)
    t=(test_rule if kind=='ats' else test_total_rule)(name,sig,verbose=False)
    t.update(cor(name,f,G.ats if kind=='ats' else G.tm)); R.append(t)
    print({k:t[k] for k in('rule','disc_n','disc_win','hold_n','hold_win','disc_corr','hold_corr','promising')})
# long team-game table
H=pd.DataFrame({'i':G.index,'season':G.season,'gameday':G.gameday,'team':G.home_team,'opp':G.away_team,'home':1,'pf':G.home_score,'pa':G.away_score,'sp':G.spread_line,'gt':G.game_type,'wk':G.week,'time':G.gametime,'wd':G.weekday,'div':G.div_game})
A=pd.DataFrame({'i':G.index,'season':G.season,'gameday':G.gameday,'team':G.away_team,'opp':G.home_team,'home':0,'pf':G.away_score,'pa':G.home_score,'sp':-G.spread_line,'gt':G.game_type,'wk':G.week,'time':G.gametime,'wd':G.weekday,'div':G.div_game})
T=pd.concat([H,A]).sort_values(['team','gameday','i']).reset_index(drop=True)
T['mar']=T.pf-T.pa; T['atsm']=T.mar-T.sp  # >0 covered
T['prime']=((T.wd.isin(['Monday','Thursday']))|((T.wd=='Sunday')&(T.time>='19')))&(T.time>='19')|((T.wd=='Thursday')&(T.time>='19'))
T['prime']=T.prime.fillna(False)
g=T.groupby('team')
for c in['mar','atsm','prime','sp']: T['l_'+c]=g[c].shift(1)
T['l2_atsm']=g.atsm.shift(2); T['l3_atsm']=g.atsm.shift(3)
T['same']=g.season.shift(1)==T.season
T['nx_div']=g['div'].shift(-1); T['nx_prime']=g['prime'].shift(-1); T['nx_same']=g.season.shift(-1)==T.season
T['nx_sp']=g.sp.shift(-1)  # next-game line (known during week, from team perspective)
T['l_upset']=((g.mar.shift(1)>0)&(g.sp.shift(1)<=-3)).astype(float)
T['win']=(T.mar>0).astype(float)+0.5*(T.mar==0)
T['gp']=g.cumcount(); 
T['w_b']=T.groupby(['team','season']).win.cumsum()-T.win; T['g_b']=T.groupby(['team','season']).cumcount()
T['l_b']=T.g_b-T.w_b
for c in['l_mar','l_atsm','l_prime','l2_atsm','l3_atsm','l_upset','w_b','l_b','g_b','same']:
    pass
def tomat(col):
    h=T[T.home==1].set_index('i')[col]; a=T[T.home==0].set_index('i')[col]
    return h.reindex(G.index), a.reindex(G.index)
reg=(G.game_type=='REG')
# ---- 1 primetime blowout winner fade
h,a=tomat('l_mar'); hp,ap=tomat('l_prime'); hs,as_=tomat('same')
def pt(th,need_prime=True):
    fh=((hp==1)&(h>=th)&(hs==True)); fa=((ap==1)&(a>=th)&(as_==True))
    return fh.astype(int)-fa.astype(int)  # +1 = home is the overreaction team
for nm,th in(('PT1 off primetime win>=14, fade',14),('PT2 off primetime win>=21, fade',21),('PT3 off primetime win>=7, fade',7)):
    f=pt(th); rec(nm,-f,-f)  # fade: bet against the flagged team; feature sign = +1 means home favoured by fade
# ---- 2 playoff motivation (weeks 13+, REG)
hw,aw=tomat('w_b'); hl,al=tomat('l_b'); hg,ag=tomat('g_b')
def dead(w,l,g_,lmin): return (l>=lmin)&(g_>=11)
def alive(w,l,g_,wmin): return (w>=wmin)&(g_>=11)
def motiv(lmin,wmin,wk=13):
    ok=reg&(G.week>=wk)
    hd=dead(hw,hl,hg,lmin);ad=dead(aw,al,ag,lmin);ha=alive(hw,hl,hg,wmin);aa=alive(aw,al,ag,wmin)
    f=((ha&ad&~hd).astype(int)-(aa&hd&~ad).astype(int))*ok   # +1 home alive & away dead
    return f
for nm,(lm,wm,wk) in(('MO1 alive(>=8W) vs dead(>=9L) wk13+',(9,8,13)),('MO2 alive(>=9W) vs dead(>=10L) wk14+',(10,9,14)),('MO3 alive(>=7.5W) vs dead(>=8L) wk12+',(8,7.5,12))):
    f=motiv(lm,wm,wk); rec(nm,f,f)
# ---- 3 referee total tendency (prior seasons only)
G['ref']=G.referee
rows=[]
ref_prior={}
by=G[G.tm.notna()].groupby(['referee','season']).tm.agg(['sum','count'])
cum={}
f3=pd.Series(np.nan,index=G.index)
for s in sorted(G.season.unique()):
    pri=by[by.index.get_level_values(1)<s].groupby(level=0).sum()
    m=G.season==s
    mu=G.loc[m,'referee'].map(pri['sum']/pri['count'].where(pri['count']>=30)); 
    n=G.loc[m,'referee'].map(pri['count'])
    f3[m]=mu*(n/(n+60))  # shrunk
for nm,th in(('REF1 prior ref total resid >=1.0 shrunk',1.0),('REF2 >=0.6',0.6),('REF3 >=1.5 raw-ish',1.5)):
    rec(nm,np.where(f3>=th,1,np.where(f3<=-th,-1,0)) if True else 0,f3,'tot')
# ---- 4 big last-result overreaction
h,a=tomat('l_atsm'); h2,a2=tomat('l2_atsm'); h3,a3=tomat('l3_atsm')
hm,am=tomat('l_mar')
d1=(h-a); rec('LR1 fade last-game ATS margin diff >=14',-np.where(d1>=14,1,np.where(d1<=-14,-1,0)),-d1)
d2=((h+h2)-(a+a2))/2; rec('LR2 fade 2-game avg ATS margin diff >=10',-np.where(d2>=10,1,np.where(d2<=-10,-1,0)),-d2)
d3=((h+h2+h3)-(a+a2+a3))/3; rec('LR3 fade 3-game avg ATS margin diff >=7',-np.where(d3>=7,1,np.where(d3<=-7,-1,0)),-d3)
# ---- 5 lookahead / letdown: favourite with big next-game spot, bet underdog
hn,an=tomat('nx_div'); hnp,anp=tomat('nx_prime'); hns,ans=tomat('nx_same'); hs_,as2=tomat('sp')
hu,au=tomat('l_upset')
def look(cond_h,cond_a,minfav):
    fh=cond_h&(hs_>=minfav); fa=cond_a&(as2>=minfav)
    return fh.astype(int)-fa.astype(int)  # +1 = home favourite looking ahead -> bet away
f=look((hn==1)&(hns==True)&(hnp==1),(an==1)&(ans==True)&(anp==1),3); rec('LA1 fav(>=3) with next game div AND primetime, bet dog',-f,-f)
f=look((hn==1)&(hns==True),(an==1)&(ans==True),7); rec('LA2 fav(>=7) with next game div, bet dog',-f,-f)
f=look((hnp==1)&(hns==True),(anp==1)&(ans==True),7); rec('LA3 fav(>=7) with next game primetime, bet dog',-f,-f)
# letdown after upset win
f=((hu==1)&(hs==True)).astype(int)-((au==1)&(as_==True)).astype(int); rec('LD1 team off dog(>=3) outright win, fade',-f,-f)
pd.DataFrame(R).to_csv('results_ats.csv',index=False)
