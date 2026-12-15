# NFL matchup / home-split / streak rules, all signals use only pre-kickoff info. Score via evaluate.test_rule.
import sys, numpy as np, pandas as pd
sys.path.insert(0, '/home/user/lab')
from evaluate import test_rule, G
HERE = '/home/user/lab/matchups'
G = G.reset_index(drop=True); N = len(G)
G['key'] = G.season * 100 + G.week
reg = (G.game_type == 'REG').values
print('game types', G.game_type.value_counts().to_dict())
cov = np.sign(G.result - G.spread_line)          # +1 home covers, -1 away covers, 0 push, NaN unknown
L = pd.concat([
    pd.DataFrame({'gi': np.arange(N), 'team': G.home_team, 'home': 1, 'season': G.season, 'key': G.key, 'ats': cov}),
    pd.DataFrame({'gi': np.arange(N), 'team': G.away_team, 'home': 0, 'season': G.season, 'key': G.key, 'ats': -cov})])

# ---- Rule 1: team home-minus-road ATS win% over prior 3 seasons; top/bottom quartile of league per season
Lv = L[L.ats.notna() & (L.ats != 0)].copy(); Lv['win'] = (Lv.ats > 0).astype(float)
r1 = np.zeros(N)
for s in range(2015, 2027):
    w = Lv[(Lv.season >= s - 3) & (Lv.season <= s - 1)]
    a = w.groupby(['team', 'home']).win.agg(['mean', 'count']).unstack('home')
    d = a[('mean', 1)] - a[('mean', 0)]
    ok = (a[('count', 1)] >= 8) & (a[('count', 0)] >= 8)
    d = d[ok].dropna()
    if len(d) < 8: continue
    q25, q75 = d.quantile(.25), d.quantile(.75)
    for i in np.where(G.season.values == s)[0]:
        t = G.home_team.iat[i]
        if t in d.index: r1[i] = 1 if d[t] >= q75 else (-1 if d[t] <= q25 else 0)

# ---- Rule 2: visiting dome team / visiting warm-weather team in cold (<40F) outdoor games -> bet HOME
outdoor = G.roof.isin(['outdoors', 'open']).values
dome = G.roof.isin(['dome', 'closed']).values
Hh = pd.DataFrame({'team': G.home_team, 'season': G.season, 'dome': dome.astype(float),
                   'temp': np.where(outdoor, G.temp, np.nan)})
r2a = np.zeros(N); r2b = np.zeros(N)
cold = outdoor & (G.temp.values < 40)
for s in range(2015, 2027):
    w = Hh[(Hh.season >= s - 3) & (Hh.season <= s - 1)].groupby('team').agg(dome=('dome', 'mean'), temp=('temp', 'mean'), n=('dome', 'size'))
    domeT = set(w.index[w.dome >= 0.5]); warmT = set(w.index[(w.temp >= 62)])
    for i in np.where(G.season.values == s)[0]:
        if cold[i]:
            v = G.away_team.iat[i]
            if v in domeT: r2a[i] = 1
            if v in warmT: r2b[i] = 1

# ---- Rule 3: style matchup from pbp pass / rush EPA per play, rolling prior 8 games, as of the game's week
A = pd.read_csv(f'{HERE}/pr_team_games.csv')
def side(col):
    x = A.groupby(['game_id', 'season', 'week', col, 'typ'])[['sum', 'count']].sum().unstack('typ')
    x.columns = [f'{c}_{t}' for c, t in x.columns]
    return x.reset_index().rename(columns={col: 'team'})
TG = side('posteam').merge(side('defteam'), on=['game_id', 'season', 'week', 'team'], suffixes=('_o', '_d'))
TG['key'] = TG.season * 100 + TG.week
TG = TG.sort_values(['team', 'key'])
cols = ['sum_pass_o', 'count_pass_o', 'sum_pass_d', 'count_pass_d', 'sum_rush_o', 'count_rush_o', 'sum_rush_d', 'count_rush_d']
pre = {}
for t, g in TG.groupby('team'):
    cs = np.vstack([np.zeros(len(cols)), np.cumsum(g[cols].fillna(0).values, axis=0)])
    pre[t] = (g.key.values, cs)
def stats_at(K):
    rows = {}
    for t, (keys, cs) in pre.items():
        idx = np.searchsorted(keys, K, 'left'); lo = max(idx - 8, 0)
        if idx - lo < 4: continue
        s = cs[idx] - cs[lo]
        rows[t] = dict(pass_off=s[0] / s[1], pass_def=s[2] / s[3], rush_off=s[4] / s[5], rush_def=s[6] / s[7])
    return pd.DataFrame(rows).T
flagcache = {}
def flags_at(K):
    if K not in flagcache:
        S = stats_at(K)
        S = S.astype(float) if len(S) else pd.DataFrame(columns=['pass_off','pass_def','rush_off','rush_def'], dtype=float)
        f = pd.DataFrame(index=S.index)
        f['po_top'] = S.pass_off.rank(ascending=False) <= 10   # top-10 pass offense
        f['pd_bot'] = S.pass_def.rank(ascending=False) <= 10   # bottom-10 pass defense (highest EPA allowed)
        f['ro_top'] = S.rush_off.rank(ascending=False) <= 10
        f['rd_bot'] = S.rush_def.rank(ascending=False) <= 10
        flagcache[K] = f
    return flagcache[K]
r3p = np.zeros(N); r3r = np.zeros(N)
for i in range(N):
    f = flags_at(G.key.iat[i]); h, a = G.home_team.iat[i], G.away_team.iat[i]
    g = lambda c, t: bool(f[c].get(t, False))
    r3p[i] = int(g('po_top', h) and g('pd_bot', a)) - int(g('po_top', a) and g('pd_bot', h))
    r3r[i] = int(g('ro_top', h) and g('rd_bot', a)) - int(g('ro_top', a) and g('rd_bot', h))

# ---- Rule 4: division rematch in same season -> bet the team that lost the first meeting
r4 = np.zeros(N)
sub = G[(G.div_game == 1) & reg].copy()
sub['pair'] = ['-'.join(sorted([h, a])) for h, a in zip(sub.home_team, sub.away_team)]
for (s, p), g in sub.groupby(['season', 'pair']):
    g = g.sort_values('key')
    if len(g) < 2: continue
    first, second = g.iloc[0], g.iloc[1]
    if pd.isna(first.result) or first.result == 0: continue
    loser = first.away_team if first.result > 0 else first.home_team
    r4[second.name] = 1 if loser == second.home_team else -1

# ---- Rule 5: body clock. 5a West visitor at 13:00 local in an East stadium (1pm ET); 5b East visitor, West home, 19:00+ local
EAST = {'ATL','BAL','BUF','CAR','CIN','CLE','DET','IND','JAX','MIA','NE','NYG','NYJ','PHI','PIT','TB','WAS'}
WEST = {'LA','LAC','LV','OAK','SD','SEA','SF'}
hour = G.gametime.str.split(':').str[0].astype(float).values
neu = (G.location != 'Home').values
r5a = np.array([1 if (a in WEST and h in EAST and hr == 13 and not nu) else 0 for a, h, hr, nu in zip(G.away_team, G.home_team, hour, neu)])
r5b = np.array([1 if (a in EAST and h in WEST and hr >= 19 and not nu) else 0 for a, h, hr, nu in zip(G.away_team, G.home_team, hour, neu)])

# ---- Rule 6: ATS streaks (pushes skipped). Fade team on 3+ ATS win streak, back team on 3+ ATS loss streak
Lt = L.sort_values(['team', 'key', 'home']).reset_index(drop=True)
enter = np.zeros(len(Lt)); prev = None; run = 0
for i, (t, a) in enumerate(zip(Lt.team.values, Lt.ats.values)):
    if t != prev: run = 0; prev = t
    enter[i] = run
    if a > 0: run = run + 1 if run > 0 else 1
    elif a < 0: run = run - 1 if run < 0 else -1
Lt['enter'] = enter
Lt['s'] = np.where(Lt.enter >= 3, -1, np.where(Lt.enter <= -3, 1, 0))
sh = Lt[Lt.home == 1].set_index('gi').s.reindex(range(N)).fillna(0).values
sa = Lt[Lt.home == 0].set_index('gi').s.reindex(range(N)).fillna(0).values
r6 = np.sign(sh - sa)

rules = {'R1_home_split_3yr': r1, 'R2a_visitor_dome_cold_outdoor': r2a, 'R2b_visitor_warm_cold_outdoor': r2b,
         'R3a_pass_off_top10_vs_def_bot10': r3p, 'R3b_rush_off_top10_vs_def_bot10': r3r,
         'R4_div_rematch_bet_first_loser': r4, 'R5a_West_visitor_1pm_ET': r5a,
         'R5b_East_visitor_night_West': r5b, 'R6_ATS_streak_fade_win_back_loss': r6}
out = []
for name, sig in rules.items():
    sig = np.where(reg, sig, 0)
    out.append(test_rule(name, sig, verbose=False))
    out.append(test_rule(name + '_REVERSED', -sig, verbose=False))
R = pd.DataFrame(out)
R.to_csv(f'{HERE}/results.csv', index=False)
print(R[['rule', 'disc_n', 'disc_win', 'hold_n', 'hold_win', 'hold_ci', 'promising']].to_string(index=False))
print('nonzero bets per rule:', {k: int((np.where(reg, v, 0) != 0).sum()) for k, v in rules.items()})
