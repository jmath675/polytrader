# per game x team: pass/rush plays and EPA sums, offense and defense (defteam = allowed)
import pandas as pd, pyarrow.parquet as pq, glob
frames=[]
for y in range(2012,2027):
    p=f'/home/user/nfl/raw/pbp_{y}.parquet'
    try: d=pd.read_parquet(p,columns=['game_id','season','week','posteam','defteam','pass','rush','epa'])
    except Exception as e: print('skip',y,e); continue
    d=d[(d['pass']==1)|(d['rush']==1)].dropna(subset=['posteam','defteam','epa'])
    d['typ']=d['pass'].map({1:'pass',0:'rush'}).fillna('rush')
    d.loc[d['pass']==1,'typ']='pass'; d.loc[(d['pass']!=1),'typ']='rush'
    g=d.groupby(['game_id','season','week','posteam','defteam','typ']).epa.agg(['sum','count']).reset_index()
    frames.append(g)
A=pd.concat(frames); A.to_csv('pr_team_games.csv',index=False); print(A.shape, A.season.min(), A.season.max())
