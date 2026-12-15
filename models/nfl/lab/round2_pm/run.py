import pandas as pd, numpy as np
D='/mnt/project-files/polymarket/models/nfl/inweek/'
M=pd.read_pickle('M.pkl'); sn=pd.read_csv(D+'nfl_pm_snapshots.csv')
M['W']=np.where(M.team_is_home,M.team_final_price,1-M.team_final_price)   # margin>h
M['h']=M.home_thresh
def S(col): return np.where(M.team_is_home,M[col],1-M[col])
for k in ['h1','h6','h24','h0']: M['S_'+k]=S('p_'+k)
M['per']=np.where(M.season==2025,'2025',np.where(M.week<=8,'disc26','hold26'))
SN=sn.pivot_table(index='game_id',columns='snapshot',values='home_spread')
def fee(p): return .0695*p*(1-p)
def score(d, name, rows):
    # d: rows with game_id, per, price (paid), won (0/1). EV per contract in cents
    d=d.copy(); d['ev']=(d.won-d.price-fee(d.price))*100
    for per in ['disc26','hold26','2025','all']:
        x=d if per=='all' else d[d.per==per]
        if len(x)==0: rows.append(dict(idea=name,per=per,n_games=0));continue
        g=x.groupby('game_id').agg(ev=('ev','mean'),w=('won','mean'),pr=('price','mean'),k=('ev','size'))
        n=len(g); se=g.ev.std()/np.sqrt(n) if n>1 else np.nan
        rows.append(dict(idea=name,per=per,n_games=n,n_contracts=len(x),ev_c=round(g.ev.mean(),2),se_c=round(se,2),
          win=round(g.w.mean()*100,1),avg_price=round(g.pr.mean()*100,1),t=round(g.ev.mean()/se,2) if se==se and se>0 else np.nan))
rows=[]
# helper: bet side given sign (+1 home-over, -1 under) per row
def bets(d,side,col):
    d=d.copy(); s=side
    d['price']=np.where(s>0,d[col],1-d[col]); d['won']=np.where(s>0,d.W,1-d.W); return d
# ---- Idea 1: PM vs SB gap
G=M.drop_duplicates('game_id').set_index('game_id')[['spread_line','result','per']]
for snap,col in [('T-1h','S_h1'),('T-6h','S_h6')]:
  for thr in [0.5,1.0]:
    gap=(SN[snap]-G.spread_line).dropna(); gg=gap[gap.abs()>=thr]
    parts=[]
    for gid,gp in gg.items():
        d=M[(M.game_id==gid)&M[col].notna()]
        if len(d)==0: continue
        d=d[(d.h-G.spread_line[gid]).abs()<=0.51]  # rungs adjacent to SB number
        if len(d)==0: continue
        parts.append(bets(d,-np.sign(gp),col))
    if parts: score(pd.concat(parts),f'1 gap{thr} {snap} bet toward SB',rows)
    # also plain ATS: toward SB vs closing line
    # (win% vs SB close)
    r=G.loc[gg.index]; ok=r.result.notna()&(r.result!=r.spread_line)
    cov=(r.result>r.spread_line)[ok]; side=(-np.sign(gg))[ok]; w=((cov*2-1)==side)
    for per in ['disc26','hold26','2025']:
        ww=w[r.per[ok]==per]; rows.append(dict(idea=f'1b gap{thr} {snap} toward-SB ATS vs SB close (win% only)',per=per,n_games=len(ww),win=round(ww.mean()*100,1) if len(ww) else np.nan))
# ---- Idea 2: ladder consistency (LOO logistic fit of logit(S) on h)
def ladder(d,col):
    d=d[d[col].between(.03,.97)]
    res=[]
    for gid,g in d.groupby('game_id'):
        if len(g)<8: continue
        x=g.h.values; y=np.log(g[col].values/(1-g[col].values))
        for i in range(len(g)):
            k=np.arange(len(g))!=i
            b=np.polyfit(x[k],y[k],1); fit=1/(1+np.exp(-(b[0]*x[i]+b[1])))
            res.append((g.index[i],fit))
    f=pd.DataFrame(res,columns=['i','fit']).set_index('i'); return d.join(f,how='inner')
for col in ['S_h1','S_h6']:
    L=ladder(M,col)
    for thr in [.03,.05]:
        r=L.fit-L[col]  # >0: home-over cheap
        d=L[r.abs()>=thr]; side=np.sign(r[r.abs()>=thr]); 
        score(bets(d,side,col),f'2 ladder resid>={thr*100:.0f}c {col}',rows)
        d2=d[d[col].between(.1,.9)]; score(bets(d2,side[d2.index],col),f'2 ladder resid>={thr*100:.0f}c {col} mid(10-90)',rows)
# ---- Idea 3: tails (buy YES on contract-as-listed at price p) at h1 and h6
for col,pc in [('p_h1','h1'),('p_h6','h6')]:
    d=M[M[col].notna()].copy(); d['price']=d[col]; d['won']=d.team_final_price
    score(d[d.price>.8],f'3 fav tail >80c {pc}',rows); score(d[(d.price>.9)],f'3 fav tail >90c {pc}',rows)
    score(d[(d.price<.2)&(d.price>.03)],f'3 dog tail 3-20c {pc}',rows)
    score(d[(d.price<.1)&(d.price>.02)],f'3 dog tail 2-10c {pc}',rows)
    # fade fav tail: buy NO
    e=d[d.price>.8].copy(); e['price']=1-e.price; e['won']=1-e.won; score(e,f'3 fade fav tail>80c {pc}',rows)
# ---- Idea 4: stale rungs: unchanged >=3h at T-1h, PM line moved >=1pt since T-6h
mv=(SN['T-1h']-SN['T-6h'])
d=M[M.S_h1.notna()&M.stale_h.notna()].copy(); d['mv']=d.game_id.map(mv)
for sh in [3,6]:
  for thr in [.5,1.0]:
    x=d[(d.stale_h>=sh)&(d.mv.abs()>=thr)&d.S_h1.between(.05,.95)]
    score(bets(x,np.sign(x.mv),'S_h1'),f'4 stale>={sh}h move>={thr} buy move direction',rows)
    xf=d[(d.stale_h<1)&(d.mv.abs()>=thr)&d.S_h1.between(.05,.95)]
    score(bets(xf,np.sign(xf.mv),'S_h1'),f'4c fresh<1h move>={thr} (control)',rows)
# ---- Idea 5: last-hour drift: bet rung nearest PM line at the end of the move
for a,b,cola,colb,lab in [('T-6h','T-1h','S_h6','S_h1','6h->1h'),('T-1h','last','S_h1','S_h0','1h->last')]:
  for thr in [.5,1.0]:
    mvv=(SN[b]-SN[a]).dropna(); gg=mvv[mvv.abs()>=thr]; parts=[]
    for gid,v in gg.items():
        d=M[(M.game_id==gid)&M[colb].notna()]
        if len(d)==0: continue
        d=d[(d.h-SN[b][gid]).abs()<=1.0]
        if len(d)==0: continue
        parts.append(bets(d,np.sign(v),colb))   # momentum: bet home-over if moved toward home
    if parts:
        P=pd.concat(parts); score(P,f'5 momentum {lab} move>={thr}',rows)
        P2=P.copy(); P2['price']=1-P.price; P2['won']=1-P.won; score(P2,f'5 reversion {lab} move>={thr}',rows)
R=pd.DataFrame(rows); R.to_csv('results.csv',index=False)
pd.set_option('display.width',250); pd.set_option('display.max_rows',500)
print(R.drop(columns=['avg_price']).to_string(index=False))
