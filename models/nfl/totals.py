"""NFL over/unders with no betting lines as inputs. No bets.
Total = league average + how efficient both offenses are against these defenses (EPA per play) + both QBs + wind. Same split as independent.py:
settings picked on even seasons 2000-2022 (`train`), scored once on odd seasons 2001-2021 (`test`).
Usage: python models/nfl/totals.py train | test"""
import sys
import numpy as np, pandas as pd
import independent as I

LAM = 8.0
BASE, EPA_W, QB_W, WIND_W = 2.4, 38.7, 0.28, -0.25   # fit on the training seasons by `train`
FIRST_WEEK, MIN_GAP = 4, 2.0                    # sides are named from week 4, at 2+ points from the book


def inputs(te, done, asof, season):
    """avg = recent points per game; epa = both teams' offense + defense, in EPA per play above average, from games before asof."""
    tr, w = I.past(done.dropna(subset=["home_epa", "away_epa"]), asof, season)
    teams = pd.Index(sorted(set(done.home_team) | set(done.away_team)))
    n, m, r = len(teams), len(tr), np.arange(len(tr))
    X = np.zeros((2 * m, 2 * n + 1))   # offense, defense (allowed), average
    h, a = teams.get_indexer(tr.home_team), teams.get_indexer(tr.away_team)
    X[r, h] = X[m + r, a] = X[r, n + a] = X[m + r, n + h] = X[:, 2 * n] = 1
    w2 = np.tile(w, 2)
    b = np.linalg.solve(X.T @ (X * w2[:, None]) + np.diag(np.r_[np.full(2 * n, LAM), 1e-6]), X.T @ (w2 * np.r_[tr.home_epa, tr.away_epa]))
    h, a = teams.get_indexer(te.home_team), teams.get_indexer(te.away_team)
    return te.assign(avg=np.average(tr.total, weights=w), epa_sum=b[h] + b[a] + b[n + h] + b[n + a])


def final(d):
    return d.avg + BASE + EPA_W * d.epa_sum + QB_W * d.qb_exp_sum + WIND_W * d.mph


def add_wind(g):
    return g.assign(mph=np.where(g.roof.isin(["outdoors", "open"]), g.wind.fillna(I.N.CALM), 0.0))


def walk(g, seasons):
    g = add_wind(g)
    done = g[g.result.notna()]
    return pd.concat([inputs(te, done, te.gameday.min(), s) for (s, _), te in done[done.season.isin(seasons)].groupby(["season", "week"])])


def report(d, name):
    gap, y = d.pred_total - d.total_line, d.total - d.total_line
    won = y * np.sign(gap)
    def hit(m):
        w = won[m & (won != 0)]
        return f"{(w > 0).mean():.1%} +- {50 / max(len(w), 1) ** .5:.1f} of {len(w)}"
    late = d.week >= FIRST_WEEK
    print(f"{name}: {len(d)} games, avg miss {abs(d.total - d.pred_total).mean():.2f} (closing line {abs(y).mean():.2f}), bias {(d.pred_total - d.total).mean():+.1f}; wins: all {hit(gap != 0)}; "
          f"rule (week {FIRST_WEEK}+, {MIN_GAP:g}+ points) {hit(late & (abs(gap) >= MIN_GAP))}; 4+ {hit(late & (abs(gap) >= 4))}")


def evaluate(seasons, fit=False):
    d = I.scored(walk(I.history(max(seasons)), seasons))
    if fit:
        X = np.c_[np.ones(len(d)), d.epa_sum, d.qb_exp_sum, d.mph]
        s, d["pred_total"] = d.season.values, 0.0
        solve = lambda m: np.linalg.lstsq(X[m], (d.total - d.avg).values[m], rcond=None)[0]
        for q in np.unique(s):   # each season scored with weights from the others
            d.loc[s == q, "pred_total"] = d.avg.values[s == q] + X[s == q] @ solve(s != q)
        print("BASE, EPA_W, QB_W, WIND_W =", solve(s > 0).round(3).tolist())
    else:
        d["pred_total"] = final(d)
    report(d[d.season >= 2010], "2010 on")
    if min(seasons) < 2010:
        report(d[d.season < 2010], "before 2010")
    return d


if __name__ == "__main__":
    {"train": lambda: evaluate(I.TRAIN, True), "test": lambda: evaluate(I.TEST)}[sys.argv[1]]()
