"""Which teams have their playoff seed locked before the last regular-season week: they rest starters.
Plays the last week out with coin flips and the NFL tiebreakers; locked = the same playoff seed every time."""
import numpy as np

TEAMS = "BUF MIA NE NYJ BAL CIN CLE PIT HOU IND JAX TEN DEN KC LV LAC DAL NYG PHI WAS CHI DET GB MIN ATL CAR NO TB ARI LA SF SEA".split()
NO, DIV, CONF = {t: i for i, t in enumerate(TEAMS)}, np.arange(32) // 4, np.arange(32) // 16
EPS = 1e-9


def tables(home, away, result):
    """(wins, games played) for every pair of teams, 32 x 32."""
    W, P = np.zeros((2, 32, 32))
    h, a, r = [NO[t] for t in home], [NO[t] for t in away], np.asarray(result, float)
    np.add.at(P, (h, a), 1); np.add.at(P, (a, h), 1)
    np.add.at(W, (h, a), (np.sign(r) + 1) / 2); np.add.at(W, (a, h), (1 - np.sign(r)) / 2)
    return W, P


def seeds(W, P, rng):
    """[AFC, NFC] team numbers in seed order (1-8)."""
    pct = lambda k, m: W[k][:, m].sum(1) / np.maximum(P[k][:, m].sum(1), 1)
    w = W.sum(1) / P.sum(1)
    sov, sos = (W @ w) / np.maximum(W.sum(1), 1), (P @ w) / P.sum(1)

    def best(k, wild):
        k = np.array(k); k = k[w[k] >= w[k].max() - EPS]
        if wild and len(k) > 1: k = np.array([best(k[DIV[k] == d], False) for d in np.unique(DIV[k])])   # one team per division first
        while len(k) > 1:
            n, sub, common = len(k), np.ix_(k, k), (P[k] > 0).all(0)
            h2h = pct(k, k)
            if wild and n > 2: h2h = ((P[sub] > 0).sum(1) == n - 1) & (W[sub] >= P[sub]).all(1)   # three or more: only a sweep counts
            shared = pct(k, common) if common.sum() >= (4 if wild else 1) else np.zeros(n)
            conf = pct(k, CONF == CONF[k[0]])
            for s in [h2h, *([conf, shared] if wild else [pct(k, DIV == DIV[k[0]]), shared, conf]), sov[k], sos[k], rng.random(n)]:
                top = s >= s.max() - EPS
                if not top.all(): k = k[top]; break   # start over with whoever is left
        return k[0]

    def order(k, n):
        k, out = list(k), []
        for _ in range(n): out.append(best(k, True)); k.remove(out[-1])
        return out

    out = []
    for c in (0, 16):
        winners = [best(range(d, d + 4), False) for d in range(c, c + 16, 4)]
        out.append(order(winners, 4) + order(set(range(c, c + 16)) - set(winners), 4))
    return out


def locked(g, sims=1500):
    """(home, away) 1.0 where the team's seed is locked, for g = whole seasons. Only last-week games count; its results are never read."""
    reg = g[g.game_type == "REG"]
    last = reg.week == reg.groupby("season").week.transform("max")
    out = np.zeros((2, len(g)))
    for s, d in reg.groupby("season"):
        end = d[last[d.index]]
        if end.week.iloc[0] < 17: continue   # the season's schedule is cut short
        ahead = last[d.index] | d.result.isna()   # an unplayed earlier game is a coin flip too
        now, todo = d[~ahead], d[ahead]
        W0, P0 = tables(now.home_team, now.away_team, now.result)
        rng, slots, seen = np.random.default_rng(int(s)), 7 if s >= 2020 else 6, [set() for _ in TEAMS]
        for _ in range(sims):
            W, P = tables(todo.home_team, todo.away_team, rng.choice([-1, 1], len(todo)))
            place = {t: i for conf in seeds(W0 + W, P0 + P, rng) for i, t in enumerate(conf[:slots])}
            for t in range(32): seen[t].add(place.get(t, slots))   # slots = misses the playoffs
            if all(len(x) > 1 or slots in x for x in seen): break   # nobody can still be locked
        lock = {t for t in TEAMS if len(seen[NO[t]]) == 1 and slots not in seen[NO[t]]}
        for i, side in enumerate(("home_team", "away_team")):
            out[i][g.index.get_indexer(end.index)] = end[side].isin(lock)
    return out
