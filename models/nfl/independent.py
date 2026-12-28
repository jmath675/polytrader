"""NFL spreads with no betting lines as inputs, from the last 5 seasons only (2022 on) -> state/nfl_independent.csv. No bets.
Ridge fit on past margins gives team ratings, home field and QB value; missing non-QB starters, rest and locked seeds are added after.
Spreads are home margins (+ = home favored). Mixing in EPA margins made it worse on 2023-24, so it is left out.
Settings were picked on 2023-24 (`tune`) and scored once on 2025 to week 15 of 2026 (`backtest`), each week from earlier games only.
Usage: python models/nfl/independent.py [tune | backtest]   (no argument: next 8 days)"""
import os, sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N
from stakes import locked

FIRST, HELD_OUT, DATA, OUT = 2022, 2025, "data/nfl/%s.csv.gz", "state/nfl_independent.csv"
SET = dict(lam=12.0, hl=250.0, off=0.7)   # shrinkage, half-life in days, discount per past season
EXTRA = dict(out=-1.0, rest=0.2, lock=-4.5)   # points per missing starter, per extra day of rest, for a locked seed: 2023-24 fits (-1.2, 0.3, -9.1) cut back because they are noisy
QB_PEN = 1.0     # light pull toward 0 on the QB weight


def prepare(g, qb, qb_cols):
    """Adds the QB gap (points) by actual and expected starter, and the rest gap. qb_cols = (home, away) columns naming the QB to predict with."""
    g, qb = g[g.season >= FIRST].reset_index(drop=True), qb[qb.season >= FIRST]
    for out, cols in (("qb_act", ("home_qb_id", "away_qb_id")), ("qb_exp", qb_cols)):
        x, y = N.qb_values(g.assign(home_qb=g[cols[0]], away_qb=g[cols[1]]), qb, g)
        g[out] = (np.array(x) - np.array(y)) * N.DB_PER_GAME
    g["rest"] = (g.home_rest - g.away_rest).clip(-7, 7)
    return g


def matrix(g, qb, teams):
    X, r = np.zeros((len(g), len(teams) + 2)), np.arange(len(g))   # teams, home field, QB
    X[r, teams.get_indexer(g.home_team)] = 1
    X[r, teams.get_indexer(g.away_team)] = -1
    X[:, -2], X[:, -1] = g.location == "Home", g[qb]
    return X


def fit(done, asof, season, lam, hl, off):
    """Ratings from games before asof."""
    tr = done[done.gameday < asof]
    teams = pd.Index(sorted(set(done.home_team) | set(done.away_team)))
    X = matrix(tr, "qb_act", teams)
    w = 0.5 ** ((asof - tr.gameday).dt.days.values / hl) * off ** (season - tr.season.values)
    pen = np.r_[np.full(len(teams), lam), 1e-6, QB_PEN]
    return teams, np.linalg.solve(X.T @ (X * w[:, None]) + np.diag(pen), X.T @ (w * tr.result.values))


def walk(g, seasons, s):
    """Base margin for each past game of these seasons, from earlier weeks only."""
    done, out = g[g.result.notna()], []
    for (season, _), te in done[done.season.isin(seasons)].groupby(["season", "week"]):
        teams, b = fit(done, te.gameday.min(), season, **s)
        out.append(te.assign(base=matrix(te, "qb_exp", teams) @ b))
    return pd.concat(out)


def final(d):
    return d.base + sum(c * d[k] for k, c in EXTRA.items())


def history():
    g = pd.read_csv(DATA % "games", parse_dates=["gameday"], low_memory=False).replace({"home_team": N.MOVED, "away_team": N.MOVED})
    g = g[(g.season >= FIRST) & ((g.season < 2026) | (g.week <= 15))]   # week 16 of 2026 on is kept for live testing
    g = g.merge(pd.read_csv(DATA % "expected_qb"), on="game_id", how="left").reset_index(drop=True)
    g = prepare(g, pd.read_csv(DATA % "qb_dropbacks"), ("home_qb_exp", "away_qb_exp"))
    ids = pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")
    h, a = N.missing(g, pd.read_csv(DATA % "injuries"), pd.read_csv(DATA % "snaps"), ids)
    lh, la = locked(g)
    return g.assign(out=h - a, lock=lh - la)


def score(job):
    g, s = job
    d = walk(g, (2023, 2024), s)
    return ((d.result - d.base) ** 2).mean() ** 0.5, s


def tune():
    g = history(); g = g[g.season < HELD_OUT]
    grid = [dict(zip(SET, v)) for v in product((3, 6, 12, 18, 25), (120, 250, 500, 1000), (.5, .7, .9))]
    with ProcessPoolExecutor() as ex:
        r = sorted(ex.map(score, [(g, s) for s in grid], chunksize=8), key=lambda x: x[0])
    print(len(r), "settings; best typical errors:", *[f"{e:.3f} {s}" for e, s in r[:4]], f"worst {r[-1][0]:.3f}", sep="\n")
    d = walk(g, (2023, 2024), r[0][1])
    X = d[list(EXTRA)].values.astype(float); y = (d.result - d.base).values
    XtX = np.linalg.inv(X.T @ X); c = XtX @ X.T @ y
    se = np.sqrt(np.diag(XtX) * ((y - X @ c) ** 2).mean())
    print("extras:", {k: f"{v:+.2f} +- {e:.2f}" for k, v, e in zip(EXTRA, c, se)})


def backtest():
    d = walk(history(), (2025, 2026), SET); d["pred"] = final(d)
    gap, res = d.pred - d.spread_line, (d.result - d.spread_line) * np.sign(d.pred - d.spread_line)
    hit = {k: f"{(res[(abs(gap) >= k) & (res != 0)] > 0).mean():.1%} of {((abs(gap) >= k) & (res != 0)).sum()}" for k in (0, 1, 2, 3, 4)}
    miss = lambda p: f"{abs(d.result - p).mean():.2f}"
    print(f"{len(d)} games 2025+: avg miss model {miss(d.pred)}, closing line {miss(d.spread_line)}, home-field-only {miss(1.7)}; "
          f"gap to line {abs(gap).mean():.2f}; wins vs line by gap {hit}")
    return d


def main():
    now, g = pd.Timestamp.now(tz="UTC"), N.load_games()
    g = g[g.season >= FIRST].reset_index(drop=True)
    up = N.upcoming(g, now)
    N.PREDS = OUT
    if up.empty:
        N.save_preds(pd.DataFrame(columns=["game_id", "start_utc"]), g); print("no games in the next 8 days"); return
    season = int(up.season.max())
    hist = pd.read_csv(N.QB_HIST)
    last = int(hist.season.max())
    qb = pd.concat([hist[hist.season < last], N.current_dropbacks(range(last, season + 1))])
    h, a = N.load_missing(g, [season])
    this = g[g.season == season]
    lh, la = locked(this)
    g["out"], g["lock"] = h - a, pd.Series(lh - la, this.index).reindex(g.index).fillna(0)
    chart, out = N.starters(season)
    for s in ("home", "away"):
        g[f"{s}_exp"], g[f"{s}_name"] = g[f"{s}_qb_id"], g[f"{s}_qb_name"]
        for i, r in g.loc[up.index].iterrows():
            g.loc[i, [f"{s}_exp", f"{s}_name"]] = N.starter((r[f"{s}_qb_id"], r[f"{s}_qb_name"]), chart.get(r[f"{s}_team"], []), r.week, out)
    g = prepare(g, qb, ("home_exp", "away_exp"))
    teams, b = fit(g[g.result.notna()], now.tz_localize(None).normalize() + pd.Timedelta(days=1), season, **SET)
    d = g.loc[up.index].assign(start=up.start)
    d["base"] = matrix(d, "qb_exp", teams) @ b
    N.save_preds(pd.DataFrame({"game_id": d.game_id, "start_utc": d.start.dt.strftime("%Y-%m-%dT%H:%MZ"), "week": d.week, "away": d.away_team, "home": d.home_team,
        "pred_margin": final(d).round(1), "book_margin": d.spread_line, "away_qb": d.away_name, "home_qb": d.home_name}), g)
    print(f"{len(d)} games; home field {b[-2]:.1f}, QB weight {b[-1]:.2f}")


if __name__ == "__main__":
    {"tune": tune, "backtest": backtest}.get(" ".join(sys.argv[1:]), main)()
