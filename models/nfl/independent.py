"""NFL spreads with no betting lines as inputs, from the last 5 seasons only (2022 on) -> state/nfl_independent.csv. No bets.
Ridge fit on past margins gives team ratings, home field and QB value. 20% of the spread comes from a second model of matchups: each offense
against the other defense on yards per dropback and per carry, sack, pressure and turnover rates. Then missing non-QB players by salary (injury
report and injured reserve), short weeks, byes and locked seeds are added. Spreads are home margins (+ = home favored).
Settings were picked on 2023-24 (`tune`) and scored on 2025 to week 15 of 2026 (`backtest`), each week from earlier games only.
That second set has been looked at twice, and the injury weight was changed after seeing it, so live games from week 17 of 2026 are the real test.
Usage: python models/nfl/independent.py [tune | backtest | data]   (no argument: next 8 days; data = rebuild the saved tables)"""
import os, sys
from concurrent.futures import ProcessPoolExecutor
from itertools import product
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N
from stakes import locked

FIRST, HELD_OUT, DATA, OUT = 2022, 2025, "data/nfl/%s.csv.gz", "state/nfl_independent.csv"
SET = dict(lam=12.0, hl=250.0, off=0.7)   # shrinkage, half-life in days, discount per past season
EXTRA = dict(out=-30.0, short=-0.5, bye=0.2, lock=-4.5)   # points per unit of missing salary, per day short of a normal week, per extra day of rest, for a locked seed:
#   2023-24 fits: -51 +- 12, +0.9 +- 2.0, 0.3 +- 0.2, -7.9 +- 4.6. The short-week penalty is judgment, not data: only 66 games had a gap.
#   out was -50 at first; the held-out seasons gave -21 (2025) and -1 (2026), so it was cut to -30 after seeing them (all four seasons together: -36)
SALARY_CAP, NO_SALARY = 0.05, 0.005   # a player counts for his yearly pay as a share of the salary cap, at most 5% (1.5 points)
NORMAL_WEEK = 6.5   # days between kickoffs; less is a short week (Sunday night to Thursday night = 4.0)
STATS = ["pass_yds", "rush_yds", "sacks", "pressures", "turnovers"]   # per dropback, carry, dropback, dropback, play
MATCH_W, MATCH_LAM = 0.2, 10.0   # share of the spread from the matchup model, shrinkage of its ratings
MATCH = dict(gap_pass_yds=5.65, gap_rush_yds=5.04, gap_sacks=-1.99, gap_pressures=-1.77, gap_turnovers=-7.16,   # points per unit, fit on 2023-24
             clash_pass_yds=16.95, clash_rush_yds=-26.56, clash_sacks=2.91, clash_pressures=-1.01, clash_turnovers=-14.13)
KEY = ["season", "week", "team"]
QB_PEN = 1.0     # light pull toward 0 on the QB weight


def prepare(g, qb, qb_cols):
    """Adds the QB gap (points) by actual and expected starter, and the rest gap. qb_cols = (home, away) columns naming the QB to predict with."""
    g, qb = g[g.season >= FIRST].reset_index(drop=True), qb[qb.season >= FIRST]
    for out, cols in (("qb_act", ("home_qb_id", "away_qb_id")), ("qb_exp", qb_cols)):
        x, y = N.qb_values(g.assign(home_qb=g[cols[0]], away_qb=g[cols[1]]), qb, g)
        g[out] = (np.array(x) - np.array(y)) * N.DB_PER_GAME
    start = g.gameday + pd.to_timedelta(g.gametime.fillna("13:00") + ":00")
    t = pd.concat([pd.DataFrame(dict(i=g.index, side=s, team=g[f"{s}_team"], season=g.season, start=start)) for s in ("home", "away")]).sort_values("start")
    t["days"] = t.groupby(["season", "team"]).start.diff().dt.total_seconds() / 86400
    days = t.pivot(index="i", columns="side", values="days").fillna(7)   # openers count as a normal week
    short, bye = (NORMAL_WEEK - days).clip(0, 3), (days - 7).clip(0, 7)
    return g.assign(short=short.home - short.away, bye=bye.home - bye.away)


def add_stats(g, stats):
    t = stats.set_index(["game_id", "team"])[STATS]
    for s in ("home", "away"):
        g[[f"{s}_{k}" for k in STATS]] = t.reindex(pd.MultiIndex.from_arrays([g.game_id, g[f"{s}_team"]])).values
    return g


def missing(g, inj, ir, snaps, ids, pay):
    """Home minus away: salary value of players Out/Doubtful or on injured reserve x their snap share over the team's last 8 games.
    Someone gone for months counts little, since the ratings already show it. Pay = latest contract signed by that season."""
    games = pd.concat([g[["game_id", "season", "week", "gameday", f"{s}_team"]].rename(columns={f"{s}_team": "team"}) for s in ("home", "away")])
    games = games.sort_values(["gameday", "game_id"])
    games["no"] = games.groupby("team").cumcount()
    x = pd.concat([inj[inj.report_status.isin(["Out", "Doubtful"])], ir])
    x = x[x.position != "QB"].replace({"team": N.MOVED}).drop_duplicates(KEY + ["gsis_id"])[KEY + ["gsis_id"]].merge(games[KEY + ["no", "game_id"]], on=KEY)
    snaps = snaps.replace({"team": N.MOVED}).merge(ids, left_on="pfr_player_id", right_on="pfr_id").merge(games[KEY + ["no"]], on=KEY)
    snaps["share"] = snaps[["offense_pct", "defense_pct"]].max(axis=1)
    x = x.merge(snaps[["gsis_id", "team", "no", "share"]], on=["gsis_id", "team"], suffixes=("", "_played"))
    x = x[(x.no_played < x.no) & (x.no_played >= x.no - 8)]
    p = x[["gsis_id", "season"]].drop_duplicates().merge(pay, on="gsis_id")
    p = p[p.year_signed <= p.season].sort_values(["year_signed", "apy_cap_pct"]).drop_duplicates(["gsis_id", "season"], keep="last")
    x = x.merge(p[["gsis_id", "season", "apy_cap_pct"]], on=["gsis_id", "season"], how="left")
    tot = (x.share / 8 * x.apy_cap_pct.fillna(NO_SALARY).clip(upper=SALARY_CAP)).groupby([x.game_id, x.team]).sum()
    h, a = (tot.reindex(pd.MultiIndex.from_arrays([g.game_id, g[f"{s}_team"]])).fillna(0).values for s in ("home", "away"))
    return h - a


def matchups(te, done, asof, season):
    """Per stat, in standard deviations: gap_ = home offense + away defense minus the reverse; clash_ = the same as products (strength on weakness)."""
    tr = done[done.gameday < asof].dropna(subset=[f"{s}_{k}" for s in ("home", "away") for k in STATS])
    teams = pd.Index(sorted(set(done.home_team) | set(done.away_team)))
    n, m, r = len(teams), len(tr), np.arange(len(tr))
    h, a = teams.get_indexer(tr.home_team), teams.get_indexer(tr.away_team)
    X = np.zeros((2 * m, 2 * n + 2))   # offense, defense (yards etc. allowed), average, home
    X[r, h] = X[m + r, a] = X[r, n + a] = X[m + r, n + h] = X[:, 2 * n] = X[r, 2 * n + 1] = 1
    w = np.tile(0.5 ** ((asof - tr.gameday).dt.days.values / SET["hl"]) * SET["off"] ** (season - tr.season.values), 2)
    Y = np.r_[tr[[f"home_{k}" for k in STATS]].values, tr[[f"away_{k}" for k in STATS]].values].astype(float)
    B = np.linalg.solve(X.T @ (X * w[:, None]) + np.diag(np.r_[np.full(2 * n, MATCH_LAM), 1e-6, 1e-6]), X.T @ (Y * w[:, None])) / Y.std(axis=0)
    o, d, h, a = B[:n], B[n:2 * n], teams.get_indexer(te.home_team), teams.get_indexer(te.away_team)
    return pd.DataFrame(np.c_[o[h] + d[a] - o[a] - d[h], o[h] * d[a] - o[a] * d[h]], te.index, [f"gap_{k}" for k in STATS] + [f"clash_{k}" for k in STATS])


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
        out.append(te.assign(base=matrix(te, "qb_exp", teams) @ b, home_edge=b[-2] * (te.location == "Home")).join(matchups(te, done, te.gameday.min(), season)))
    return pd.concat(out)


def final(d):
    match = d.home_edge + sum(c * d[k] for k, c in MATCH.items())
    return (1 - MATCH_W) * d.base + MATCH_W * match + sum(c * d[k] for k, c in EXTRA.items())


def fetch(seasons):
    """(injured reserve by week, per-play team stats by game) from nflverse."""
    get = lambda path, cols: pd.concat([pd.read_csv(f"{N.NV}/{path % y}", usecols=cols, low_memory=False) for y in seasons])
    ir = get("weekly_rosters/roster_weekly_%s.csv", KEY + ["gsis_id", "position", "status"])
    t = get("stats_team/stats_team_week_%s.csv", ["season", "week", "game_id", "team", "attempts", "carries", "passing_yards", "rushing_yards", "sacks_suffered",
                                                "sack_yards_lost", "passing_interceptions", "fumbles_lost_total"])
    p = get("pfr_advstats/advstats_week_pass_%s.csv", ["game_id", "team", "times_pressured"]).groupby(["game_id", "team"]).times_pressured.sum().reset_index()
    t = t.replace({"team": N.MOVED}).merge(p.replace({"team": N.MOVED}), on=["game_id", "team"], how="left")
    db = t.attempts + t.sacks_suffered
    t["pass_yds"], t["rush_yds"] = (t.passing_yards - t.sack_yards_lost.abs()) / db, t.rushing_yards / t.carries
    t["sacks"], t["pressures"], t["turnovers"] = t.sacks_suffered / db, t.times_pressured / db, (t.passing_interceptions + t.fumbles_lost_total) / (db + t.carries)
    return ir[ir.status == "RES"].drop(columns="status"), t[["season", "week", "game_id", "team"] + STATS].round(4)


def salaries():
    c = pd.read_csv(f"{N.NV}/contracts/historical_contracts.csv.gz", usecols=["gsis_id", "year_signed", "apy_cap_pct"], low_memory=False).dropna()
    return c[(c.apy_cap_pct > 0) & (c.year_signed >= 2010)]


def player_ids():
    return pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")


def data():
    """Saved tables stop at week 15 of 2026, like the backtest."""
    ir = pd.concat([pd.read_csv(f"{N.NV}/weekly_rosters/roster_weekly_{y}.csv", usecols=KEY + ["gsis_id", "position", "status"], low_memory=False).query("status == 'RES'")
                    for y in range(2013, 2027)]).drop(columns="status")
    for name, d in (("ir", ir), ("team_rates", fetch(range(FIRST, 2027))[1]), ("salaries", salaries())):
        (d if name == "salaries" else d[(d.season < 2026) | (d.week <= 15)]).to_csv(DATA % name, index=False)


def history():
    g = pd.read_csv(DATA % "games", parse_dates=["gameday"], low_memory=False).replace({"home_team": N.MOVED, "away_team": N.MOVED})
    g = g[(g.season >= FIRST) & ((g.season < 2026) | (g.week <= 15))]   # week 16 of 2026 on is kept for live testing
    g = g.merge(pd.read_csv(DATA % "expected_qb"), on="game_id", how="left").reset_index(drop=True)
    g = add_stats(prepare(g, pd.read_csv(DATA % "qb_dropbacks"), ("home_qb_exp", "away_qb_exp")), pd.read_csv(DATA % "team_rates"))
    inj = pd.read_csv(DATA % "injuries")
    out = missing(g, inj[inj.season >= FIRST], pd.read_csv(DATA % "ir").query("season >= @FIRST"), pd.read_csv(DATA % "snaps"), player_ids(), pd.read_csv(DATA % "salaries"))
    lh, la = locked(g)
    return g.assign(out=out, lock=lh - la)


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
    M = [c for c in d if c.startswith(("gap_", "clash_"))]
    sd, y = d[M].std().values, (d.result - d.home_edge).values
    Z = d[M].values / sd
    print("matchup weights:", dict(zip(M, (np.linalg.solve(Z.T @ Z + 100 * np.eye(len(M)), Z.T @ y) / sd).round(2).tolist())))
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
    ir, stats = fetch([season])
    ir = pd.concat([ir] + [ir[ir.week == ir.week.max()].assign(week=w) for w in up.week.unique() if w > ir.week.max()])   # next week's list is not out yet
    snaps = pd.concat([pd.read_csv(f"{N.NV}/snap_counts/snap_counts_{y}.csv") for y in (season - 1, season)])
    old = pd.read_csv(DATA % "team_rates")
    g = add_stats(g, pd.concat([old[old.season < season], stats]))
    this = g[g.season == season]
    lh, la = locked(this)
    g["out"] = missing(g, pd.read_csv(f"{N.NV}/injuries/injuries_{season}.csv"), ir, snaps, player_ids(), salaries())
    g["lock"] = pd.Series(lh - la, this.index).reindex(g.index).fillna(0)
    chart, out = N.starters(season)
    for s in ("home", "away"):
        g[f"{s}_exp"], g[f"{s}_name"] = g[f"{s}_qb_id"], g[f"{s}_qb_name"]
        for i, r in g.loc[up.index].iterrows():
            g.loc[i, [f"{s}_exp", f"{s}_name"]] = N.starter((r[f"{s}_qb_id"], r[f"{s}_qb_name"]), chart.get(r[f"{s}_team"], []), r.week, out)
    g = prepare(g, qb, ("home_exp", "away_exp"))
    done, day = g[g.result.notna()], now.tz_localize(None).normalize() + pd.Timedelta(days=1)
    teams, b = fit(done, day, season, **SET)
    d = g.loc[up.index].assign(start=up.start)
    d["base"], d["home_edge"] = matrix(d, "qb_exp", teams) @ b, b[-2] * (d.location == "Home")
    d = d.join(matchups(d, done, day, season))
    N.save_preds(pd.DataFrame({"game_id": d.game_id, "start_utc": d.start.dt.strftime("%Y-%m-%dT%H:%MZ"), "week": d.week, "away": d.away_team, "home": d.home_team,
        "pred_margin": final(d).round(1), "book_margin": d.spread_line, "away_qb": d.away_name, "home_qb": d.home_name,
        "injuries": (EXTRA["out"] * d.out).round(1), "rest": (EXTRA["short"] * d.short + EXTRA["bye"] * d.bye).round(1)}), g)
    print(f"{len(d)} games; home field {b[-2]:.1f}, QB weight {b[-1]:.2f}")


if __name__ == "__main__":
    {"tune": tune, "backtest": backtest, "data": data}.get(" ".join(sys.argv[1:]), main)()
