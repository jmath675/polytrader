"""NFL spreads with no betting lines as inputs -> state/nfl_independent.csv. No bets. Spreads are home margins (+ = home favored).
Spread = team ratings from past margins + a little of the ratings from success rate and special teams, QB value, home field, sack matchup (each
offense against the other defense), rest, missing non-QB players by salary and locked seeds. The weights are the ones that best matched closing lines
on the training seasons: lines are far less noisy than results, and the weights also predicted results better on the test seasons.
Ratings use the current and 4 past seasons. Settings were picked on even seasons 2000-2022 only (`train`). Odd seasons 2001-2021 are the test set
(`test`): look at it once, then it is used up. 2023 on was used by an earlier version. Before 2012 the QB is the one who actually started, so games
where a team changed QB are left out of the scores there.
Usage: python models/nfl/independent.py [train | test | data]   (no argument: next 8 days; data = rebuild the saved injury tables)"""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N
from stakes import locked

DATA, OUT = "data/nfl/%s.csv.gz", "state/nfl_independent.csv"
TRAIN, TEST = range(2000, 2023, 2), range(2001, 2022, 2)
HL, OFF, YEARS = 300.0, 0.5, 4       # half-life in days, discount per past season, past seasons used
LAM, MATCH_LAM, QB_PEN = 3.0, 10.0, 1.0   # shrinkage of the ratings, of the matchup ratings, and of the QB weight
SUCCESS, SPECIAL = 87.0, 0.89          # points per unit of success-rate margin, per special-teams EPA
MARGIN_W, SUCCESS_W, QB_W = 0.69, 0.14, 0.73   # weights of the two ratings and of the QB gap
HOME, HOME_TREND = 2.29, -0.042      # home field in 2011 and its change per season
EXTRA = dict(gap_sacks=-1.29, out=-15.0, short=-0.47, bye=0.15, lock=-2.5)   # points per unit
SALARY_CAP, NO_SALARY = 0.05, 0.005  # a missing player counts for his yearly pay as a share of the salary cap, at most 5% (0.75 points)
NORMAL_WEEK = 6.5                    # days between kickoffs; less is a short week (Sunday night to Thursday night = 4.0)
MIN_GAP = 1.5                        # points of disagreement with the book before the file names a side
STRONG = (4, 3.0)                    # strong sides: from this week on, at this gap. Picked on the training seasons (56% of 513)
STATS, KEY = ["sacks"], ["season", "week", "team"]


def rest(g):
    """(home minus away) days short of a normal week, extra days of rest."""
    start = g.gameday + pd.to_timedelta(g.gametime.fillna("13:00") + ":00")
    t = pd.concat([pd.DataFrame(dict(i=g.index, side=s, team=g[f"{s}_team"], season=g.season, start=start)) for s in ("home", "away")]).sort_values("start")
    t["days"] = t.groupby(["season", "team"]).start.diff().dt.total_seconds() / 86400
    days = t.pivot(index="i", columns="side", values="days").fillna(7)   # openers count as a normal week
    short, bye = (NORMAL_WEEK - days).clip(0, 3), (days - 7).clip(0, 7)
    return short.home - short.away, bye.home - bye.away


def prepare(g, team, qb, qb_cols):
    """Adds the QB gap in points (actual and expected starter), rest, the success margin and per-play stats. qb_cols = (home, away) expected QB columns.
    team = one row per game and offense: plays, dropbacks, epa, success, sacks, interceptions, fumbles_lost, st_epa."""
    g = g.reset_index(drop=True)
    for out, cols in (("qb_act", ("home_qb_id", "away_qb_id")), ("qb_exp", qb_cols)):
        x, y = N.qb_values(g.assign(home_qb=g[cols[0]], away_qb=g[cols[1]]), qb, g)
        g[out] = (np.array(x) - np.array(y)) * N.DB_PER_GAME
        g[out + "_sum"] = (np.array(x) + np.array(y)) * N.DB_PER_GAME
    g["short"], g["bye"] = rest(g)
    t = team.replace({"posteam": N.MOVED}).drop_duplicates(["game_id", "posteam"]).set_index(["game_id", "posteam"])
    t = pd.DataFrame({"success": t.success / t.plays, "special": t.st_epa, "sacks": t.sacks / t.dropbacks, "epa": t.epa / t.plays})
    h, a = (t.reindex(pd.MultiIndex.from_arrays([g.game_id, g[f"{s}_team"]])) for s in ("home", "away"))
    for k in STATS + ["epa"]:
        g[f"home_{k}"], g[f"away_{k}"] = h[k].values, a[k].values
    m = SUCCESS * (h.success.values - a.success.values) + SPECIAL * (h.special.values - a.special.values)
    return g.assign(steady=np.where(np.isnan(m), g.result, m))   # no play-by-play yet: use the score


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


def matrix(g, qb, teams):
    X, r = np.zeros((len(g), len(teams) + 2)), np.arange(len(g))   # teams, home field, QB
    X[r, teams.get_indexer(g.home_team)] = 1
    X[r, teams.get_indexer(g.away_team)] = -1
    X[:, -2], X[:, -1] = g.location == "Home", g[qb]
    return X


def past(done, asof, season):
    """Games before asof and their weights."""
    tr = done[(done.gameday < asof) & (done.season >= season - YEARS)]
    return tr, 0.5 ** ((asof - tr.gameday).dt.days.values / HL) * OFF ** (season - tr.season.values)


def fit(done, asof, season, lam=LAM):
    """Team ratings, home field and QB weight: one column from margins, one from the success margin."""
    tr, w = past(done, asof, season)
    teams = pd.Index(sorted(set(done.home_team) | set(done.away_team)))
    X = matrix(tr, "qb_act", teams)
    pen = np.r_[np.full(len(teams), lam), 1e-6, QB_PEN]
    return teams, np.linalg.solve(X.T @ (X * w[:, None]) + np.diag(pen), X.T @ (tr[["result", "steady"]].values.astype(float) * w[:, None]))


def matchups(te, done, asof, season):
    """Per stat, in standard deviations: home offense + away defense, minus the reverse."""
    tr, w = past(done.dropna(subset=[f"{s}_{k}" for s in ("home", "away") for k in STATS]), asof, season)
    teams = pd.Index(sorted(set(done.home_team) | set(done.away_team)))
    n, m, r, w = len(teams), len(tr), np.arange(len(tr)), np.tile(w, 2)
    h, a = teams.get_indexer(tr.home_team), teams.get_indexer(tr.away_team)
    X = np.zeros((2 * m, 2 * n + 2))   # offense, defense (allowed), average, home
    X[r, h] = X[m + r, a] = X[r, n + a] = X[m + r, n + h] = X[:, 2 * n] = X[r, 2 * n + 1] = 1
    Y = np.r_[tr[[f"home_{k}" for k in STATS]].values, tr[[f"away_{k}" for k in STATS]].values].astype(float)
    B = np.linalg.solve(X.T @ (X * w[:, None]) + np.diag(np.r_[np.full(2 * n, MATCH_LAM), 1e-6, 1e-6]), X.T @ (Y * w[:, None])) / Y.std(axis=0)
    h, a = teams.get_indexer(te.home_team), teams.get_indexer(te.away_team)
    return pd.DataFrame(B[h] + B[n + a] - B[a] - B[n + h], te.index, [f"gap_{k}" for k in STATS])


def predict(te, done, asof, season):
    teams, b = fit(done, asof, season)
    d = te.join(matchups(te, done, asof, season))
    X = matrix(te, "qb_exp", teams)
    team = X[:, :-2] @ b[:-2]
    d["base"] = MARGIN_W * team[:, 0] + SUCCESS_W * team[:, 1] + QB_W * X[:, -1] * b[-1, 0] + X[:, -2] * (HOME + HOME_TREND * (season - 2011))
    return d.assign(pred=final(d)), b


def final(d):
    return d.base + sum(c * d[k] for k, c in EXTRA.items())


def walk(g, seasons):
    """Predict each past game of these seasons from earlier weeks only."""
    done = g[g.result.notna()]
    return pd.concat([predict(te, done, te.gameday.min(), s)[0] for (s, _), te in done[done.season.isin(seasons)].groupby(["season", "week"])])


def salaries():
    c = pd.read_csv(f"{N.NV}/contracts/historical_contracts.csv.gz", usecols=["gsis_id", "year_signed", "apy_cap_pct"], low_memory=False).dropna()
    return c[(c.apy_cap_pct > 0) & (c.year_signed >= 2010)]


def player_ids():
    return pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")


def reserve(seasons):
    """Players on injured reserve, by week."""
    ir = pd.concat([pd.read_csv(f"{N.NV}/weekly_rosters/roster_weekly_{y}.csv", usecols=KEY + ["gsis_id", "position", "status"], low_memory=False).query("status == 'RES'") for y in seasons])
    return ir.drop(columns="status")


def data():
    ir = reserve(range(2013, 2027))
    ir[(ir.season < 2026) | (ir.week <= 15)].to_csv(DATA % "ir", index=False)
    salaries().to_csv(DATA % "salaries", index=False)


def history(last):
    """Every game from 1999 to season `last`, ready for walk()."""
    read = lambda k: pd.read_csv(DATA % k, low_memory=False).query(f"season <= {last}")
    g = read("games").replace({"home_team": N.MOVED, "away_team": N.MOVED}).assign(gameday=lambda x: pd.to_datetime(x.gameday))
    g = g[g.result.notna()].merge(pd.read_csv(DATA % "expected_qb"), on="game_id", how="left")
    for s in ("home", "away"):
        g[f"{s}_qb_exp"] = g[f"{s}_qb_exp"].fillna(g[f"{s}_qb_id"])
    team = read("team_games").merge(read("team_extra")[["game_id", "posteam", "st_epa"]], on=["game_id", "posteam"], how="left")
    g = prepare(g, team, read("qb_dropbacks"), ("home_qb_exp", "away_qb_exp"))
    new = g[g.season >= 2013]   # snap counts start then
    out = missing(new, read("injuries"), read("ir"), read("snaps"), player_ids(), pd.read_csv(DATA % "salaries"))
    g["out"], g["lock"] = pd.Series(out, new.index).reindex(g.index).fillna(0), 0.0
    full = g[g.season >= 2002]   # today's divisions
    lh, la = locked(full)
    g.loc[full.index, "lock"] = lh - la
    return g


def scored(d):
    """Drops games before 2012 where a team started a different QB than the week before."""
    t = pd.concat([d[["season", "gameday", "game_id", f"{s}_team", f"{s}_qb_id"]].set_axis(["season", "gameday", "game_id", "team", "qb"], axis=1) for s in ("home", "away")]).sort_values("gameday", ignore_index=True)
    before = t.groupby(["season", "team"]).qb.shift()
    new = t.game_id[(before != t.qb) & before.notna()]
    return d[(d.season >= 2012) | ~d.game_id.isin(new)]


def report(d, name):
    gap = d.pred - d.spread_line
    won, y = (d.result - d.spread_line) * np.sign(gap), d.result - d.spread_line
    def hit(k, when=True):
        w = won[(abs(gap) >= k) & (won != 0) & when]
        return f"{(w > 0).mean():.1%} +- {50 / max(len(w), 1) ** .5:.1f} of {len(w)}"
    print(f"{name}: {len(d)} games, avg miss {abs(d.result - d.pred).mean():.2f} (closing line {abs(y).mean():.2f}); points won per point of gap "
          f"{(gap * y).sum() / (gap ** 2).sum():+.2f}; wins vs closing line: all {hit(0)}; 1.5+ {hit(1.5)}; 3+ {hit(3)}; strong {hit(STRONG[1], d.week >= STRONG[0])}")


def evaluate(seasons):
    d = scored(walk(history(max(seasons)), seasons))
    report(d[d.season >= 2010], "2010 on")
    if min(seasons) < 2010:
        report(d[d.season < 2010], "before 2010")
    return d


def current(season):
    """This season's play-by-play as (team table, QB table), same definitions as the saved ones."""
    p = pd.read_csv(f"{N.NV}/pbp/play_by_play_{season}.csv.gz", low_memory=False, usecols=["game_id", "season", "week", "posteam", "play_type", "qb_dropback", "epa",
                    "success", "interception", "fumble_lost", "sack", "id", "name"])
    p = p[p.epa.notna() & p.posteam.notna()]
    key = ["game_id", "season", "week", "posteam"]
    st = p[p.play_type.isin(["punt", "kickoff", "field_goal", "extra_point"])].groupby(key).epa.sum().rename("st_epa")
    p = p[p.play_type.isin(["pass", "run"])]
    team = p.groupby(key).agg(plays=("epa", "size"), dropbacks=("qb_dropback", "sum"), epa=("epa", "sum"), success=("success", "sum"), interceptions=("interception", "sum"),
                              fumbles_lost=("fumble_lost", "sum"), sacks=("sack", "sum")).join(st).fillna({"st_epa": 0}).reset_index()
    return team, p[p.qb_dropback == 1].groupby(key + ["id"]).agg(name=("name", "last"), dropbacks=("epa", "size"), epa=("epa", "sum")).reset_index()


def first_seen(new, old, now):
    """Keeps the first line and prediction saved for each game (the early-week bet), next to the latest ones."""
    first = pd.DataFrame({"game_id": new.game_id, "first_at": now.strftime("%Y-%m-%dT%H:%MZ"), "first_line": new.book_margin, "first_pred": new.pred_margin})
    first = first[first.first_line.notna()]
    if "first_at" in old:
        kept = old.loc[old.first_at.notna(), first.columns]
        first = pd.concat([kept, first[~first.game_id.isin(kept.game_id)]])
    return new.merge(first, on="game_id", how="left")


def live(now):
    """(every game of the last seasons ready for predict(), rows of the next 8 days, this season's injured reserve, injury report and snaps), or None."""
    g = N.load_games()
    up = N.upcoming(g, now)
    if up.empty:
        return None
    season = int(up.season.max())
    g = g[g.season >= season - YEARS].reset_index(drop=True)
    up = N.upcoming(g, now)
    chart, out = N.starters(season)
    for s in ("home", "away"):
        g[f"{s}_exp"], g[f"{s}_name"] = g[f"{s}_qb_id"], g[f"{s}_qb_name"]
        for i, r in g.loc[up.index].iterrows():
            g.loc[i, [f"{s}_exp", f"{s}_name"]] = N.starter((r[f"{s}_qb_id"], r[f"{s}_qb_name"]), chart.get(r[f"{s}_team"], []), r.week, out)
    old = lambda k: pd.read_csv(DATA % k, low_memory=False).query(f"season < {season}")
    team, qb = current(season)
    team = pd.concat([old("team_games").merge(old("team_extra")[["game_id", "posteam", "st_epa"]], on=["game_id", "posteam"], how="left"), team])
    g = prepare(g, team, pd.concat([old("qb_dropbacks"), qb]), ("home_exp", "away_exp"))
    ir = reserve([season])
    ir = pd.concat([ir] + [ir[ir.week == ir.week.max()].assign(week=w) for w in up.week.unique() if w > ir.week.max()])   # next week's list is not out yet
    snaps = pd.concat([pd.read_csv(f"{N.NV}/snap_counts/snap_counts_{y}.csv") for y in (season - 1, season)])
    inj = pd.read_csv(f"{N.NV}/injuries/injuries_{season}.csv")
    g["out"] = missing(g, inj, ir, snaps, player_ids(), salaries())
    this = g[g.season == season]
    lh, la = locked(this)
    g["lock"] = pd.Series(lh - la, this.index).reindex(g.index).fillna(0)
    return g, up, ir, inj, snaps


def main():
    import totals as T
    now = pd.Timestamp.now(tz="UTC")
    N.PREDS, old = OUT, pd.read_csv(OUT) if os.path.exists(OUT) else pd.DataFrame()
    got = live(now)
    if got is None:
        N.save_preds(pd.DataFrame(columns=["game_id", "start_utc"]), N.load_games()); print("no games in the next 8 days"); return
    g, up = got[:2]
    season, done, day = int(up.season.max()), g[g.result.notna()], now.tz_localize(None).normalize() + pd.Timedelta(days=1)
    d, b = predict(g.loc[up.index].assign(start=up.start), done, day, season)
    d["pred_total"] = T.final(T.inputs(N.add_weather(d, now), done, day, season))
    gap = d.pred - d.spread_line
    side = np.where(gap >= MIN_GAP, d.home_team, np.where(gap <= -MIN_GAP, d.away_team, ""))
    over = d.pred_total - d.total_line
    N.save_preds(first_seen(pd.DataFrame({"game_id": d.game_id, "start_utc": d.start.dt.strftime("%Y-%m-%dT%H:%MZ"), "week": d.week, "away": d.away_team, "home": d.home_team,
        "pred_margin": d.pred.round(1), "book_margin": d.spread_line, "side": side, "strong": (d.week >= STRONG[0]) & (abs(gap) >= STRONG[1]), "away_qb": d.away_name, "home_qb": d.home_name,
        "pred_total": d.pred_total.round(1), "book_total": d.total_line, "total_side": np.where((d.week < T.FIRST_WEEK) | ~(abs(over) >= T.MIN_GAP), "", np.where(over > 0, "over", "under")),
        "injuries": (EXTRA["out"] * d.out).round(1), "rest": (EXTRA["short"] * d.short + EXTRA["bye"] * d.bye).round(1),
        "matchups": sum(EXTRA[f"gap_{k}"] * d[f"gap_{k}"] for k in STATS).round(1)}), old, now), g)
    print(f"{len(d)} games; home field {HOME + HOME_TREND * (season - 2011):.1f}, QB weight {QB_W * b[-1, 0]:.2f}")


if __name__ == "__main__":
    {"train": lambda: evaluate(TRAIN), "test": lambda: evaluate(TEST), "data": data}.get(" ".join(sys.argv[1:]), main)()
