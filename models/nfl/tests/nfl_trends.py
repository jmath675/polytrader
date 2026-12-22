"""Backtest classic podcast-style NFL betting trends on free nflverse closing lines.
In-sample 1999-2016 (where trends get 'found'), out-of-sample 2017-now.
Break-even: Polymarket US spread at ~50c + taker fee 0.0695*p*(1-p) -> 51.74%.
Usage: python nfl_trends.py [games.csv]"""
import sys, math, pandas as pd

SRC = sys.argv[1] if len(sys.argv) > 1 else 'https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv'
SPLIT, BE = 2017, 0.5 + 0.0695 * 0.25  # cost per $1 payout at 50c
WEST = {'SEA', 'SF', 'LA', 'LAR', 'LAC', 'SD', 'OAK', 'LV', 'ARI'}
EAST = {'NE', 'NYJ', 'NYG', 'BUF', 'MIA', 'PHI', 'WAS', 'BAL', 'PIT', 'CLE', 'CIN', 'DET', 'ATL', 'CAR', 'TB', 'JAX', 'IND'}

g = pd.read_csv(SRC)
g = g[g.result.notna() & g.spread_line.notna()].copy()
g['hour'] = g.gametime.str[:2].astype(float)
rows = []
for s, o in (('home', 'away'), ('away', 'home')):
    t = pd.DataFrame({'game_id': g.game_id, 'season': g.season, 'week': g.week, 'gtype': g.game_type,
        'date': g.gameday, 'weekday': g.weekday, 'hour': g.hour, 'team': g[f'{s}_team'], 'opp': g[f'{o}_team'],
        'home': s == 'home', 'neutral': g.location == 'Neutral', 'divg': g.div_game == 1,
        'rest': g[f'{s}_rest'], 'opp_rest': g[f'{o}_rest'], 'wind': g.wind, 'roof': g.roof,
        'total_line': g.total_line, 'total': g.total})
    sign = 1 if s == 'home' else -1
    t['spread'] = -sign * g.spread_line          # team's handicap, negative = favored
    t['margin'] = sign * g.result
    t['ats'] = t.margin + t.spread                # >0 cover, 0 push
    t['ml'] = g[f'{s}_moneyline']
    rows.append(t)
L = pd.concat(rows).sort_values(['team', 'date']).reset_index(drop=True)
grp = L.groupby(['team', 'season'])
L['prev_margin'] = grp.margin.shift()
L['prev_ats'] = grp.ats.shift()
L['prev_home'] = grp.home.shift()
L['wins_before'] = grp.margin.transform(lambda m: (m > 0).cumsum().shift().fillna(0))
L['games_before'] = grp.cumcount()
L['win_pct'] = L.wins_before / L.games_before.where(L.games_before > 0)
opp = L[['game_id', 'team', 'win_pct', 'prev_margin', 'prev_ats']].rename(columns=lambda c: 'opp_' + c if c != 'game_id' else c)
L = L.merge(opp, left_on=['game_id', 'opp'], right_on=['game_id', 'opp_team'])
fav, dog = L.spread < 0, L.spread > 0
reg = L.gtype == 'REG'

# Side trends (bet the team in rows where mask is True). Each published-style angle.
SIDE = {
    'Home underdogs': L.home & dog & ~L.neutral,
    'Home dogs +7 or more': L.home & (L.spread >= 7),
    'Divisional underdogs': L.divg & dog,
    'Divisional dogs +7 or more': L.divg & (L.spread >= 7),
    'Road favorites': ~L.home & fav & ~L.neutral,
    'Off bye (rest 10+) vs normal rest': (L.rest >= 10) & (L.opp_rest <= 8),
    'Off bye as favorite': (L.rest >= 10) & (L.opp_rest <= 8) & fav,
    'Off blowout loss (20+)': L.prev_margin <= -20,
    'Off blowout loss as dog': (L.prev_margin <= -20) & dog,
    'Fade team off blowout win (bet opp)': L.opp_prev_margin >= 20,
    'Off SU loss, favored (bounce back)': (L.prev_margin < 0) & fav,
    'Off ATS loss vs team off ATS win': (L.prev_ats < 0) & (L.opp_prev_ats > 0),
    'Winning team as dog vs losing fav': dog & (L.win_pct > .5) & (L.opp_win_pct < .5) & (L.games_before >= 4),
    'Big dogs +10 or more': L.spread >= 10,
    'Dogs getting +3 exactly': L.spread == 3,
    'Late season dogs (wk 15+)': reg & (L.week >= 15) & dog,
    'Playoff underdogs': (L.gtype != 'REG') & dog,
    'East home vs West team at 1pm (bet home)': L.home & L.opp.isin(WEST) & L.team.isin(EAST) & (L.hour <= 13),
    'Thursday road dogs': (L.weekday == 'Thursday') & ~L.home & dog & reg,
    'Primetime underdogs': (L.hour >= 19) & dog,
    'Short rest road team (<=5 days)': (L.rest <= 5) & ~L.home & reg,
    'Season opener (wk1) dogs': reg & (L.week == 1) & dog,
}

G = L.drop_duplicates('game_id')  # one row per game for totals
TOT = {  # True = bet UNDER
    'Divisional unders': (G.divg, True),
    'Primetime unders (7pm+)': (G.hour >= 19, True),
    'Thursday unders': ((G.weekday == 'Thursday') & (G.gtype == 'REG'), True),
    'Wind 15+ mph unders': (G.wind >= 15, True),
    'High total 50+ unders': (G.total_line >= 50, True),
    'Low total <=38 overs': (G.total_line <= 38, False),
    'Playoff unders': (G.gtype != 'REG', True),
    'Late season (wk 15+) unders': ((G.gtype == 'REG') & (G.week >= 15), True),
    'Dome overs': (G.roof.isin(['dome', 'closed']), False),
}

def p_greater(w, n, p):  # one-sided normal approx to binomial
    return 0.5 * math.erfc((w - n * p) / math.sqrt(2 * n * p * (1 - p))) if n else float('nan')

out = []
def add(name, kind, res):  # res: Series of +1 win / -1 loss / 0 push, indexed with season
    for era, m in (('IS', res.season < SPLIT), ('OOS', res.season >= SPLIT)):
        r = res[m & (res.r != 0)].r
        n, w = len(r), int((r > 0).sum())
        out.append(dict(trend=name, kind=kind, era=era, n=n, win=w, hit=w / n if n else float('nan'),
                        roi=(w * (1 - BE) - (n - w) * BE) / (n * BE) if n else float('nan'),
                        p_vs_be=p_greater(w, n, BE)))

for k, m in SIDE.items():
    d = L[m.fillna(False).astype(bool)]
    add(k, 'side', pd.DataFrame({'season': d.season, 'r': d.ats.apply(lambda x: (x > 0) - (x < 0))}))
for k, (m, under) in TOT.items():
    d = G[m.fillna(False).astype(bool) & G.total_line.notna()]
    diff = (d.total_line - d.total) if under else (d.total - d.total_line)
    add(k, 'total', pd.DataFrame({'season': d.season, 'r': diff.apply(lambda x: (x > 0) - (x < 0))}))

R = pd.DataFrame(out).pivot(index=['trend', 'kind'], columns='era')
R.columns = [f'{b}_{a}' for a, b in R.columns]
R = R[['IS_n', 'IS_hit', 'IS_roi', 'IS_p_vs_be', 'OOS_n', 'OOS_hit', 'OOS_roi', 'OOS_p_vs_be']].reset_index()
ntests = len(R)
R['verdict'] = 'dead'
R.loc[(R.IS_hit > BE) & (R.OOS_hit > BE), 'verdict'] = 'held (weak)'
R.loc[(R.IS_hit > BE) & (R.OOS_p_vs_be < 0.05), 'verdict'] = 'held (p<.05)'
R.loc[(R.IS_hit > BE) & (R.OOS_p_vs_be < 0.05 / ntests), 'verdict'] = 'SURVIVES (Bonferroni)'
R.loc[(R.IS_hit <= BE) & (R.OOS_hit > BE), 'verdict'] = 'new in OOS only'
R = R.sort_values('OOS_hit', ascending=False)
pd.set_option('display.width', 250); pd.set_option('display.max_columns', 20)
print(f'break-even {BE:.4f}; {ntests} trends; split {SPLIT}')
print(R.round(3).to_string(index=False))
R.round(4).to_csv(sys.argv[2] if len(sys.argv) > 2 else 'nfl_trends_results.csv', index=False)
