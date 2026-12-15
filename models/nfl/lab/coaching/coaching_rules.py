import sys, os, numpy as np, pandas as pd
sys.path.insert(0, '/home/user/lab')
from evaluate import test_rule, G
from collections import defaultdict
HERE = '/home/user/lab/coaching'
df = G.copy()
df['_d'] = pd.to_datetime(df.gameday)
N = len(df)
ok = df.spread_line.notna() & df.result.notna()

# ---- season-level coach ATS aggregates (only used for windows over seasons < s) ----
# idx: 0 win,1 loss,2 fav_w,3 fav_l,4 dog_w,5 dog_l
A = defaultdict(lambda: np.zeros(6))
for i in df.index[ok]:
    r = df.loc[i]
    for side, c in ((1, r.home_coach), (-1, r.away_coach)):
        m = (r.result - r.spread_line) * side
        if m == 0: continue
        w = m > 0
        role = 2 if r.spread_line * side > 0 else (4 if r.spread_line * side < 0 else None)
        a = A[(c, r.season)]
        a[0 if w else 1] += 1
        if role is not None: a[role + (0 if w else 1)] += 1
coaches = sorted({c for c in pd.concat([df.home_coach, df.away_coach]).unique()})
seasons = sorted(df.season.unique())

def window(c, s, lo, idx_w, idx_l, yrs=3):
    t = np.zeros(2)
    for k in range(s - yrs, s):
        if (c, k) in A: t += [A[(c, k)][idx_w], A[(c, k)][idx_l]]
    return t

# rule1 pools per season: prior 3 seasons, >=30 non-push games
pool = {}
for s in seasons:
    pct = {}
    for c in coaches:
        w, l = window(c, s, 0, 0, 1)
        if w + l >= 30: pct[c] = w / (w + l)
    if len(pct) >= 10:
        v = np.array(list(pct.values()))
        pool[s] = (pct, np.quantile(v, 0.2), np.quantile(v, 0.8))

sig = {k: np.zeros(N) for k in ['r1', 'r2', 'r3', 'r4', 'r5', 'r6a', 'r6b']}

# rule2 uses prior-3-season role-specific ATS (min 15 games in that role)
def role_pct(c, s, role):  # role 'fav' or 'dog'
    iw, il = (2, 3) if role == 'fav' else (4, 5)
    w, l = window(c, s, 0, iw, il)
    return w / (w + l) if w + l >= 15 else None

# rule1 + rule2 (season-based, no in-season state)
for i in df.index:
    r = df.loc[i]; s = r.season
    if s in pool:
        pct, q20, q80 = pool[s]
        ph, pa = pct.get(r.home_coach), pct.get(r.away_coach)
        if ph is not None and pa is not None:
            if ph >= q80 and pa <= q20: sig['r1'][i] = 1
            elif pa >= q80 and ph <= q20: sig['r1'][i] = -1
    if r.spread_line != 0 and not np.isnan(r.spread_line):
        hr = 'fav' if r.spread_line > 0 else 'dog'; ar = 'dog' if hr == 'fav' else 'fav'
        hs, as_ = role_pct(r.home_coach, s, hr), role_pct(r.away_coach, s, ar)
        if hs is not None and as_ is not None and hs != as_:
            sig['r2'][i] = 1 if hs > as_ else -1

# state-based rules, processed in gameday order
order = df.sort_values(['_d', 'game_id']).index
postbye = defaultdict(lambda: np.zeros(2))  # all prior post-bye (rest>=10) ATS
last = {}                                   # coach -> (date, margin)
pair_cov = defaultdict(lambda: defaultdict(int)); pair_n = defaultdict(int)
seen = defaultdict(set)                     # coach -> seasons coached in data
for i in order:
    r = df.loc[i]; hc, ac, s, d = r.home_coach, r.away_coach, r.season, r._d
    # rule3: post-bye ATS of the coach on bye (only if exactly one team on bye)
    hb, ab = r.home_rest >= 10, r.away_rest >= 10
    if hb != ab:
        bc, bside = (hc, 1) if hb else (ac, -1)
        w, l = postbye[bc]
        if w + l >= 15:
            p = w / (w + l)
            if p >= 0.55: sig['r3'][i] = bside
            elif p <= 0.45: sig['r3'][i] = -bside
    # rule4: first-year HC (season>=2013, no prior seasons in data), weeks 1-8, vs veteran
    if s >= 2013 and r.week <= 8:
        hR, aR = len(seen[hc]) == 0, len(seen[ac]) == 0
        hV, aV = len(seen[hc]) > 0, len(seen[ac]) > 0
        if hR and aV: sig['r4'][i] = 1
        elif aR and hV: sig['r4'][i] = -1
    # rule5: head-to-head prior meetings (>=3 decided), coach whose team covered more
    if ok[i]:
        pk = frozenset([hc, ac])
        if pair_n[pk] >= 3:
            hcv, acv = pair_cov[pk][hc], pair_cov[pk][ac]
            if hcv != acv: sig['r5'][i] = 1 if hcv > acv else -1
    # rule6: coach off a big win/loss (prior game within 14 days)
    for key, want in (('r6a', -1), ('r6b', 1)):
        st = {}
        for side, c in ((1, hc), (-1, ac)):
            if c in last:
                pd_, pm = last[c]
                if (d - pd_).days <= 14 and pm * want >= 14: st[side] = True
        if len(st) == 1:
            sig[key][i] = list(st)[0]
    # ---- updates with this game's result (after all features computed) ----
    if ok[i]:
        for side, c in ((1, hc), (-1, ac)):
            m = (r.result - r.spread_line) * side
            if m != 0 and (hb if side == 1 else ab):
                postbye[c] += [1 if m > 0 else 0, 1 if m < 0 else 0]
        pk = frozenset([hc, ac]); pair_n[pk] += 1
        if r.result - r.spread_line != 0:
            pair_cov[pk][hc if r.result > r.spread_line else ac] += 1
    if not np.isnan(r.result):
        last[hc] = (d, r.result); last[ac] = (d, -r.result)
    seen[hc].add(s); seen[ac].add(s)

names = {'r1': 'R1 top20/bottom20 prior3 ATS (min30) bet top vs bottom',
         'r2': 'R2 coach ATS in current role (dog/fav) prior3, bet higher',
         'r3': 'R3 bye team post-bye ATS (>=.55 bet / <=.45 fade)',
         'r4': 'R4 first-year HC wk1-8 bet rookie side',
         'r5': 'R5 H2H prior meetings (>=3) bet coach covering more',
         'r6a': 'R6a bet coach off loss by 14+ (<=14d)',
         'r6b': 'R6b bet coach off win by 14+ (<=14d)'}
rows = []
for k, nm in names.items():
    rows.append(test_rule(nm, sig[k], verbose=False))
    rows.append(test_rule(nm + ' [FADE]', -sig[k], verbose=False))
res = pd.DataFrame(rows)
res.to_csv(os.path.join(HERE, 'results.csv'), index=False)
pd.set_option('display.width', 250)
print(res[['rule', 'disc_n', 'disc_win', 'hold_n', 'hold_win', 'hold_ci', 'pm_T3d_n', 'promising']].to_string(index=False))
