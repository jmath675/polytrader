"""Expected spread and total for every upcoming NFL game -> state/nfl_preds.csv, team ratings -> state/nfl_ratings.csv.
Points = average + home field + offense - opponent defense + QB value + indoor + wind. Ridge fit on the last 3 seasons, recent games
count more, last season's less still. A second fit on past closing lines gives the market's own ratings; the two are blended, and the spread
moves for each side's missing non-QB starters and, in the last week, for teams whose playoff seed is locked (stakes.py). Rain or snow in the forecast lowers the total. Settings and weights were picked on 2014-19 and scored on 2020+ (see `backtest`).
QB = the starter named in the schedule file, or the top name on the depth chart if that one is missing or listed Out/Doubtful. Spreads here are home margins (+ = home favored).
Usage: python models/nfl/predict.py            (predict; runs in the nfl-model workflow)
       python models/nfl/predict.py backtest   (walk-forward 2014+, a few seconds)"""
import os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from stakes import locked

NV = "https://github.com/nflverse/nflverse-data/releases/download"
SCHEDULE = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
QB_HIST, QB_EXPECTED = "data/nfl/qb_dropbacks.csv.gz", "data/nfl/expected_qb.csv.gz"
DB_PER_GAME, K_SHRINK, REPLACEMENT, QB_HL = 36.0, 150.0, -0.15, 365.0
OFFSEASON = 0.8   # extra discount on each earlier season: rosters turn over
MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}   # the schedule uses the old names
CALM = 7.0   # mph used when there is no reading or forecast; about the outdoor average
MARKET = dict(lam=0.3, hl=60.0)   # fit settings for the market ratings: lines are less noisy than scores, so newer ones count more
M_W, OUT_PTS = (0.55, 0.37), -0.60   # spread = results ratings, market ratings, points per missing full-time non-QB starter
LOCKED = -5.0   # points for a locked seed in the last week; fit on 2014-19 with the actual starting QB known, so it is not counted twice with a QB change
T_W, T_INT = (0.32, 0.53), 6.59   # total; all weights fit to the closing line on 2014-19
RAIN = -3.0   # points off the total when the forecast has 1+ mm of rain/snow in the kickoff hour and the next three; from 2003-19 scores
FORECASTS = "data/nfl/forecast.csv.gz"   # outdoor games 2021 on: Open-Meteo's archived hours-ahead forecasts over the same 4 hours (mph, mm, cm, F)
PREDS, RATINGS = "state/nfl_preds.csv", "state/nfl_ratings.csv"


def load_games():
    g = pd.read_csv(SCHEDULE, parse_dates=["gameday"])
    g = g[g.season >= 2012].replace({"home_team": MOVED, "away_team": MOVED})
    g["indoor"] = (~g.roof.isin(["outdoors", "open"])).astype(float)   # retractable roofs are blank until game day: usually closed
    g["mph"] = np.where(g.indoor == 1, 0.0, g.wind.fillna(CALM))
    return g


def qb_values(g, qb, dates):
    """EPA per dropback above league average for home_qb/away_qb, using only dropbacks before each game.
    dates = every game with its gameday, because g may hold only upcoming games."""
    season = qb.groupby("season")[["epa", "dropbacks"]].sum()
    qb = qb.assign(rel=qb.epa - qb.dropbacks * qb.season.map(season.epa / season.dropbacks)).merge(dates[["game_id", "gameday"]], on="game_id")
    hist = {k: (d.gameday.values, d.rel.values, d.dropbacks.values) for k, d in qb.groupby("id")}
    def value(day, q):
        if q not in hist:
            return REPLACEMENT
        days, rel, n = hist[q]
        w = np.where(days < day, 0.5 ** ((day - days) / np.timedelta64(1, "D") / QB_HL), 0)
        return ((w * rel).sum() + K_SHRINK * REPLACEMENT) / ((w * n).sum() + K_SHRINK)
    return [[value(d, q) for d, q in zip(g.gameday.values, g[c])] for c in ("home_qb", "away_qb")]


def design(g, teams):
    n, m, r = len(teams), len(g), np.arange(len(g))
    h, a = teams.get_indexer(g.home_team), teams.get_indexer(g.away_team)
    X = np.zeros((2 * m, 2 * n + 5))   # offense, defense, average, home field, QB, indoor, wind
    X[r, h] = X[m + r, a] = 1
    X[r, n + a] = X[m + r, n + h] = -1
    X[:, 2 * n] = 1
    X[r, 2 * n + 1] = g.location == "Home"
    X[:, 2 * n + 2] = np.r_[g.home_qbv, g.away_qbv] * DB_PER_GAME
    X[:, 2 * n + 3], X[:, 2 * n + 4] = np.tile(g.indoor, 2), np.tile(g.mph, 2)
    return X


def fit(done, asof, season, lam=3.0, hl=250.0):
    """Ratings from games before asof."""
    tr = done[(done.gameday < asof) & (done.gameday >= asof - pd.Timedelta(days=3 * 365))]
    teams = pd.Index(sorted(set(tr.home_team) | set(tr.away_team)))
    X, y = design(tr, teams), np.r_[tr.home_score, tr.away_score].astype(float)
    w = np.tile(0.5 ** ((asof - tr.gameday).dt.days.values / hl) * OFFSEASON ** (season - tr.season.values), 2)
    pen = np.r_[np.full(2 * len(teams), lam), np.full(5, 1e-6)]
    return teams, np.linalg.solve(X.T @ (X * w[:, None]) + np.diag(pen), X.T @ (w * y))


def points(g, model):
    p = design(g, model[0]) @ model[1]
    return p[:len(g)], p[len(g):]


def market(g):
    """Past games scored by their closing line instead of the result: each team's points as the line implied them."""
    g = g.dropna(subset=["spread_line", "total_line"])
    return g.assign(home_score=(g.total_line + g.spread_line) / 2, away_score=(g.total_line - g.spread_line) / 2)


def blend(own, mkt, out=0, lock=0):
    """(home margin, total) from the (home, away) points of both fits; out = home minus away missing starters, lock = same for locked seeds."""
    (h, a), (mh, ma) = own, mkt
    return M_W[0] * (h - a) + M_W[1] * (mh - ma) + OUT_PTS * out + LOCKED * lock, T_W[0] * (h + a) + T_W[1] * (mh + ma) + T_INT


def missing(g, inj, snaps, ids):
    """(home, away) full-time non-QB starters out per game: Out/Doubtful players' snap share summed over the team's last
    8 games / 8, so someone gone for months counts little (the ratings already show it). g = the whole schedule."""
    games = pd.concat([g[["game_id", "season", "week", "gameday", f"{s}_team"]].rename(columns={f"{s}_team": "team"}) for s in ("home", "away")])
    games = games.sort_values(["gameday", "game_id"])
    games["no"] = games.groupby("team").cumcount()
    key = ["season", "week", "team"]
    inj = inj[inj.report_status.isin(["Out", "Doubtful"]) & (inj.position != "QB")].drop_duplicates(key + ["gsis_id"])
    inj = inj[key + ["gsis_id"]].replace({"team": MOVED}).merge(games[key + ["no", "game_id"]], on=key)
    snaps = snaps.replace({"team": MOVED}).merge(ids, left_on="pfr_player_id", right_on="pfr_id").merge(games[key + ["no"]], on=key)
    snaps["share"] = snaps[["offense_pct", "defense_pct"]].max(axis=1)
    x = inj.merge(snaps[["gsis_id", "team", "no", "share"]], on=["gsis_id", "team"], suffixes=("", "_played"))
    x = x[(x.no_played < x.no) & (x.no_played >= x.no - 8)]
    tot = x.groupby(["game_id", "team"]).share.sum() / 8
    return [tot.reindex(pd.MultiIndex.from_arrays([g.game_id, g[f"{s}_team"]])).fillna(0).values for s in ("home", "away")]


def load_missing(g, seasons):
    """missing() from nflverse. Injury reports for the given seasons, snaps from one season earlier too."""
    get = lambda kind, ys: pd.concat([pd.read_csv(f"{NV}/{kind}/{kind}_{y}.csv") for y in ys])
    ids = pd.read_csv(f"{NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")
    return missing(g, get("injuries", seasons), get("snap_counts", range(max(2012, min(seasons) - 1), max(seasons) + 1)), ids)


def walk(g, start=2014):
    """Predict each past week from earlier games only, with the QB expected to start. m, t = results ratings alone; margin, points = the model."""
    done, out = g[g.result.notna()], []
    lines = market(done)
    for (season, _), te in done[done.season >= start].groupby(["season", "week"]):
        x, day = te.assign(home_qbv=te.home_qbx, away_qbv=te.away_qbx), te.gameday.min()
        h, a = own = points(x, fit(done, day, season))
        margin, total = blend(own, points(x, fit(lines, day, season, **MARKET)), te.home_out - te.away_out if "home_out" in te else 0, te.home_lock - te.away_lock if "home_lock" in te else 0)
        out.append(te.assign(m=h - a, t=h + a, margin=margin, points=total))
    return pd.concat(out)


def backtest():
    g, qb = load_games(), pd.read_csv(QB_HIST)
    g = g.merge(pd.read_csv(QB_EXPECTED), on="game_id")
    g["home_qbv"], g["away_qbv"] = qb_values(g.assign(home_qb=g.home_qb_id, away_qb=g.away_qb_id), qb, g)
    g["home_qbx"], g["away_qbx"] = qb_values(g.assign(home_qb=g.home_qb_exp, away_qb=g.away_qb_exp), qb, g)
    g["home_out"], g["away_out"] = load_missing(g, range(2013, int(g.season.max()) + 1))
    g["home_lock"], g["away_lock"] = locked(g)
    new = walk(g, 2020)
    new["points"] += RAIN * (new.game_id.map(pd.read_csv(FORECASTS).set_index("game_id").precip) >= 1)
    for name, y, pred, line in (("spread", new.result, new.margin, new.spread_line), ("total", new.total, new.points, new.total_line)):
        gap, res = pred - line, (y - line) * np.sign(pred - line)
        hit = {k: f"{(res[(abs(gap) >= k) & (res != 0)] > 0).mean():.1%} of {((abs(gap) >= k) & (res != 0)).sum()}" for k in (1, 2, 3, 4)}
        print(f"{name} 2020+ ({len(new)} games): avg miss model {abs(y - pred).mean():.2f}, closing line {abs(y - line).mean():.2f}, "
              f"typical gap to line {abs(gap).mean():.2f}; wins vs line by gap {hit}")


def current_dropbacks(seasons):
    """Same table as QB_HIST, from play-by-play."""
    out = []
    for s in seasons:
        p = pd.read_csv(f"{NV}/pbp/play_by_play_{s}.csv.gz", usecols=["game_id", "season", "week", "posteam", "play_type", "qb_dropback", "epa", "id", "name"], low_memory=False)
        p = p[p.play_type.isin(["pass", "run"]) & p.epa.notna() & (p.qb_dropback == 1)]
        out.append(p.groupby(["game_id", "season", "week", "posteam", "id"]).agg(name=("name", "last"), dropbacks=("epa", "size"), epa=("epa", "sum")).reset_index())
    return pd.concat(out)


def starters(season):
    """{team: [(player id, name), ...]} QBs in depth-chart order, and {(week, player id)} listed Out or Doubtful."""
    dc = pd.read_csv(f"{NV}/depth_charts/depth_charts_{season}.csv", nrows=20000)   # newest snapshot is first; the file is 90 MB
    dc = dc[(dc.pos_abb == "QB") & dc.gsis_id.notna()]
    dc = dc[dc.dt == dc.groupby("team").dt.transform("max")].sort_values("pos_rank")
    inj = pd.read_csv(f"{NV}/injuries/injuries_{season}.csv", usecols=["week", "gsis_id", "report_status"])
    inj = inj[inj.report_status.isin(["Out", "Doubtful"])]
    return ({t: list(zip(d.gsis_id, d.player_name)) for t, d in dc.groupby("team")}, set(zip(inj.week, inj.gsis_id)))


def starter(listed, chart, week, out):
    """(id, name): the schedule's starter, then the depth chart in order, skipping blanks and Out/Doubtful."""
    return next((q for q in [listed, *chart] if pd.notna(q[0]) and (week, q[0]) not in out), (None, "unknown"))


def upcoming(g, now, days=8):
    start = pd.to_datetime(g.gameday.dt.strftime("%Y-%m-%d ") + g.gametime.fillna("13:00")).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    return g.assign(start=start)[(start > now) & (start < now + pd.Timedelta(days=days)) & g.result.isna()]


def add_weather(up, now):
    sys.path.insert(0, ".")
    from polytrader.model_bets import STADIUMS, forecast
    up["forecast"] = up["rain"] = np.nan
    for i, r in up[(up.indoor == 0) & (up.location == "Home") & up.home_team.isin(STADIUMS)].iterrows():
        try:
            f = forecast(r.home_team, r.start)
            k = f["time"].index(r.start.strftime("%Y-%m-%dT%H:00"))
            up.loc[i, "forecast"] = f["wind_speed_10m"][k]
            if r.start - now <= pd.Timedelta(days=1):   # only tested on forecasts from hours ahead
                up.loc[i, "rain"] = sum(f["precipitation"][k:k + 4])
        except Exception as x:
            print("weather skipped:", type(x).__name__); break   # api.get already retried for 30s; don't repeat that per game
    up["mph"] = np.where(up.indoor == 1, 0.0, up.forecast.fillna(CALM))
    return up


def save_preds(new, g):
    """Keep each game's last pre-kickoff prediction and fill in scores, so the file doubles as a live track record."""
    if os.path.exists(PREDS):
        old = pd.read_csv(PREDS)
        new = pd.concat([old[~old.game_id.isin(new.game_id)], new])
    res = g.drop_duplicates("game_id").set_index("game_id")
    new["result"], new["total"] = new.game_id.map(res.result), new.game_id.map(res.total)
    new.sort_values(["start_utc", "game_id"]).to_csv(PREDS, index=False)


def main():
    now, g, hist = pd.Timestamp.now(tz="UTC"), load_games(), pd.read_csv(QB_HIST)
    up = upcoming(g, now).copy()
    if up.empty:
        save_preds(pd.DataFrame(columns=["game_id", "start_utc"]), g); print("no games in the next 8 days"); return
    season = int(up.season.max())
    last = int(hist.season.max())
    qb = pd.concat([hist[hist.season < last], current_dropbacks(range(last, season + 1))])
    g["home_out"], g["away_out"] = load_missing(g, [season])
    this = g.season == season
    g.loc[this, "home_lock"], g.loc[this, "away_lock"] = locked(g[this])
    up = upcoming(g, now).copy()
    done = g[g.result.notna()].copy()
    done["home_qbv"], done["away_qbv"] = qb_values(done.assign(home_qb=done.home_qb_id, away_qb=done.away_qb_id), qb, g)
    chart, out = starters(season)
    for s in ("home", "away"):
        pick = [starter((i, n), chart.get(t, []), w, out) for i, n, t, w in zip(up[f"{s}_qb_id"], up[f"{s}_qb_name"], up[f"{s}_team"], up.week)]
        up[f"{s}_qb"], up[f"{s}_qb_name"] = [p[0] for p in pick], [p[1] for p in pick]
    up["home_qbv"], up["away_qbv"] = qb_values(up, qb, g)
    up = add_weather(up, now)
    day = now.tz_localize(None).normalize() + pd.Timedelta(days=1)
    model = teams, b = fit(done, day, season)
    m, t = blend(points(up, model), points(up, fit(market(done), day, season, **MARKET)), up.home_out - up.away_out, up.home_lock - up.away_lock)
    t = t + RAIN * (up.rain >= 1).values
    save_preds(pd.DataFrame({"game_id": up.game_id, "start_utc": up.start.dt.strftime("%Y-%m-%dT%H:%MZ"), "week": up.week, "away": up.away_team, "home": up.home_team,
        "pred_margin": m.round(1), "pred_total": t.round(1), "book_margin": up.spread_line, "book_total": up.total_line,
        "away_qb": up.away_qb_name, "home_qb": up.home_qb_name, "wind": up.forecast, "rain": up.rain,
        "away_out": up.away_out.round(2), "home_out": up.home_out.round(2)}), g)
    n = len(teams); r = pd.DataFrame({"team": teams, "offense": b[:n].round(1), "defense": b[n:2 * n].round(1)})
    r["overall"] = (r.offense + r.defense).round(1)
    r.sort_values("overall", ascending=False).to_csv(RATINGS, index=False)
    print(len(up), "games; home field %.1f, QB weight %.2f, indoor %+.1f, wind %+.2f points per team per mph" % tuple(b[2 * n + 1:]))


if __name__ == "__main__":
    backtest() if "backtest" in sys.argv[1:] else main()
