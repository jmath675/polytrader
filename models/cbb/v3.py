"""CBB v3 = the v2 ratings plus the ideas that lowered the miss (ideas.csv, cbb_acc_*):
- luck: ratings train on scores with 40% of each team's hot or cold 3-point shooting taken out
- overtime: totals are scaled back to 40 minutes, for seasons whose games file has the number of periods
- roster: preseason rating = last season's rating, plus player value kept, lost and transferred in, plus the conference average
- market: a second set of ratings fit on past sportsbook closing lines (2024 on), blended in; weights fit on 2024-25, better on 2026-27
Weights were fit on 2009-2023 and scored on 2024-27. Player value = Game Score per minute above a bench player x minutes per game.
Usage: python models/cbb/v3.py  -> backtest (2024-27, about 1 minute)"""
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
import numpy as np, pandas as pd
import history as H, pull, ratings as R
LUCK, CARRY, P = 0.4, 0.9, dict(lam=5.0, half_life=150.0)
OFF = dict(own=.745, kept=.077, lost=-.136, tin=.123, conf=.201)
DEF = dict(own=.733, kept=.080, lost=-.002, tin=.045, conf=.206)
MARKET = dict(lam=0.3, half_life=30.0)        # lines are less noisy than scores, so newer ones count more
M_W, T_W = (0.684, 0.413), (0.628, 0.331, 5.86)   # results ratings, market ratings (, constant), fit on 2024-25


def deluck(g, box):
    """Scores with LUCK x (3s made above what the season's average shooter makes on the same attempts) x 3 removed. No box score = no change."""
    b = box.set_index(["game_id", "team_id"])[["fg3m", "fg3a"]]
    avg = b.fg3m.sum() / b.fg3a.sum()
    extra = (LUCK * 3 * (b.fg3m - avg * b.fg3a)).to_dict()
    g = g.copy()
    for side in ("home", "away"):
        x = pd.Series([extra.get(k, 0.0) for k in zip(g.event_id, g[side + "_id"])], index=g.index).fillna(0.0)
        g[side + "_score"] = g[side + "_score"] - x
    if "period" in g:
        reg = 40 / (40 + 5 * (g.period.fillna(2) - 2).clip(lower=0))
        g["home_score"], g["away_score"] = g.home_score * reg, g.away_score * reg
    return g


def market(g, season):
    """Finished games scored by their closing line instead of the result: each team's points as the line implied them."""
    l = pd.read_csv(f"data/cbb/lines_{season}.csv.gz").drop_duplicates("event_id").set_index("event_id")
    margin, total = -g.event_id.map(l.close_spread), g.event_id.map(l.close_total)
    return g.assign(home_score=(total + margin) / 2, away_score=(total - margin) / 2).dropna(subset=["home_score", "away_score"])


def blend(own, mkt):
    """(margin, total) from the raw (margin, total) of both fits."""
    return M_W[0] * own[0] + M_W[1] * mkt[0], T_W[0] * own[1] + T_W[1] * mkt[1] + T_W[2]


def player_values(p):
    """One season of hist_player_seasons -> value per game for each (team, player)."""
    gs = (p.points + .4 * p.fgm - .7 * p.fga - .4 * (p.fta - p.ftm) + .7 * p.oreb + .3 * p.dreb + p.stl + .7 * p.ast + .7 * p.blk - .4 * p.pf - p.tov)
    bench = .5 * gs.sum() / p.minutes.sum()
    mpg = p.minutes / p.groupby("team_id").games.transform("max")
    return p[["team_id", "athlete_id"]].assign(val=((gs + 100 * bench) / (p.minutes + 100) - bench) * mpg)


def preseason(end, last, now, conf):
    """Prior ratings {team: (off, def)}. end = last season's final ratings, last/now = player-season rows,
    conf = {team: conference} this season. now only says who is on the team; its stats are not used."""
    v = player_values(last)
    v["here"] = pd.MultiIndex.from_frame(v[["team_id", "athlete_id"]]).isin(pd.MultiIndex.from_frame(now[["team_id", "athlete_id"]]))
    m = now[["team_id", "athlete_id"]].merge(v.rename(columns={"team_id": "old"}), on="athlete_id")
    d = pd.DataFrame({"o": {t: end[t][0] for t in conf if t in end}, "d": {t: end[t][1] for t in conf if t in end}})
    d["kept"], d["lost"] = v[v.here].groupby("team_id").val.sum(), v[~v.here].groupby("team_id").val.sum()
    d["tin"] = m[m.old != m.team_id].groupby("team_id").val.sum()
    cols = ["kept", "lost", "tin"]
    seen = d.index.isin(now.team_id) & d.index.isin(last.team_id)   # no roster yet = treat as average turnover
    d.loc[seen, cols] = d.loc[seen, cols].fillna(0)
    d.loc[~seen, cols] = np.nan
    d[cols] = (d[cols] - d[cols].mean()).fillna(0)
    c = d.index.map(conf)
    calc = lambda k, w: w["own"] * d[k] + sum(w[x] * d[x] for x in cols) + w["conf"] * d[k].groupby(c).transform("mean")
    return dict(zip(d.index, zip(calc("o", OFF), calc("d", DEF))))


def conferences(games):
    g = pd.concat([games[[s + "_id", s + "_conference_id"]].set_axis(["t", "c"], axis=1) for s in ("home", "away")]).dropna()
    return g.groupby("t").c.agg(lambda x: x.mode().iloc[0]).to_dict()


def tables(live=None):
    """History tables from the repo; season `live` is downloaded fresh instead (the repo copy only updates by hand)."""
    out = {}
    for name, f in (("games", H.games), ("team_box", H.team_box), ("player_seasons", H.players)):
        d = pd.read_csv(f"data/cbb/hist_{name}.csv.gz", low_memory=False)
        if live is not None:
            try: d = pd.concat([d[d.season != live], f(live)])
            except HTTPError as x:   # box score files don't exist until the first games are played
                if x.code != 404 or name == "games": raise
                d = d[d.season != live]
        out[name] = d
    return out


def espn_roster(team):
    r = pull.get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams/{team}/roster")
    return [int(a["id"]) for a in r.json().get("athletes", [])] if r is not None else []


def add_rosters(p, season, teams, fetch=espn_roster):
    """Player-season rows plus ESPN's listed roster for teams that haven't played this season. Without it the model assumes average turnover,
    which costs 0.3 points a game in week one. Under 8 names = not published yet, still average turnover."""
    todo = sorted(set(teams) - set(p[p.season == season].team_id))
    with ThreadPoolExecutor(6) as ex: got = dict(zip(todo, ex.map(fetch, todo)))
    return pd.concat([p, pd.DataFrame([(season, t, a) for t, ids in got.items() if len(ids) >= 8 for a in ids], columns=["season", "team_id", "athlete_id"])])


def walk(first, last, tab, step=7):
    """Walk-forward predictions per season (blended and calibrated from 2024 on, raw before), and what is needed to predict the next games: (games, prior) of the last season."""
    at = lambda name, s: tab[name][tab[name].season == s]
    end, out = None, {}
    for s in range(2019, last + 1):
        g = deluck(R.load(s), at("team_box", s))
        prior = preseason(end, at("player_seasons", s - 1), at("player_seasons", s), conferences(at("games", s))) if end else None
        if s >= first:
            out[s] = R.run(s, prior, carry=1.0, g=g, step=step, **P)[0]
            if s >= 2024:   # first full season of saved lines
                k = R.run(s, prior, carry=1.0, g=g, train=market(g, s), step=step, **MARKET)[0]
                out[s]["pred_margin"], out[s]["pred_total"] = blend((out[s].pred_margin, out[s].pred_total), (k.pred_margin, k.pred_total))
        if s < last:   # the chain of season-end ratings the weights were fit on starts each season from CARRY x last season
            end = R.run(s, end, carry=CARRY, g=g, step=400, **P)[1]
    return out, g, prior


def small_games(s):
    """Finished games between a rated team and a small school (non-D1), which R.load leaves out, and the rated teams."""
    d1 = set((k := R.load(s)).home_id) | set(k.away_id)
    g = R.finals(s)
    return g[g.home_id.isin(d1) ^ g.away_id.isin(d1)].assign(season=s), d1


def predict_small(up, g, prior, asof, first=2020):
    """Games against small schools. A small school starts from its average score against D1 teams since `first`, pulled toward all small
    schools' average (weight 4 games), then this season's games move it. Misses by 13.1 points (2024-27); one shared rating missed by 14.4."""
    past = [small_games(s) for s in range(first, int(up.season.iloc[0]) + 1)]
    rows = [z.loc[~z[a + "_id"].isin(d1), [a + "_id", a + "_score", b + "_score"]].set_axis(["t", "pf", "pa"], axis=1)
            for z, d1 in past for a, b in (("home", "away"), ("away", "home"))]
    old, now = pd.concat(rows[:-2]), past[-1][0]
    avg, q = old[["pf", "pa"]].mean(), old.groupby("t")[["pf", "pa"]].agg("sum")
    q = q.add(4 * avg).div(old.groupby("t").size() + 4, axis=0)
    ids = (set(up.home_id) | set(up.away_id) | set(now.home_id) | set(now.away_id)) - past[-1][1]
    pr = {t: (q.pf.get(t, avg.pf) - 71, 71 - q.pa.get(t, avg.pa)) for t in ids}
    return R.predict(up, R.fit(pd.concat([g, now]), asof, {**prior, **pr}, **P))


def upcoming(up, season):
    """Predictions for the games in `up`, and which of them are against a small school. Also saves this season's walk-forward ones, with final scores, as the track record."""
    tab, old = tables(live=season), R.load(season - 1)
    tab["player_seasons"] = add_rosters(tab["player_seasons"], season, set(old.home_id) | set(old.away_id))
    out, g, prior = walk(season, season, tab, step=1)
    d, real = out[season], R.load(season).set_index("event_id")
    for c in ("home_score", "away_score"):
        d[c] = d.event_id.map(real[c])   # training scores have shooting luck removed
    d[["day", "event_id", "home", "away", "neutral", "home_score", "away_score", "pred_margin", "pred_total"]].round({"pred_margin": 2, "pred_total": 1, "home_score": 0, "away_score": 0}).to_csv(
        f"data/cbb/preds_v3_{season}.csv.gz", index=False)
    asof, teams = pd.Timestamp.now(tz="UTC").floor("D"), set(g.home_id) | set(g.away_id) | set(prior)
    margin, total = blend(R.predict(up, R.fit(g, asof, prior, **P)), R.predict(up, R.fit(market(g, season), asof, prior, **MARKET)))
    n = up.home_id.isin(teams).values.astype(int) + up.away_id.isin(teams).values
    m2, t2 = predict_small(up.assign(season=season), g, prior, asof) if (n == 1).any() else (np.nan, np.nan)
    pick = lambda a, b: np.where(n == 2, a, np.where(n == 1, b, np.nan))
    return pick(margin, m2), pick(total, t2), n == 1


if __name__ == "__main__":
    out = walk(2024, 2027, tables())[0]
    d = pd.concat([x.assign(season=s) for s, x in out.items()]).dropna(subset=["pred_margin"])
    real = pd.concat([R.load(s) for s in out]).set_index("event_id")
    d["margin"] = d.event_id.map(real.home_score - real.away_score); d["total"] = d.event_id.map(real.home_score + real.away_score)
    x = d.merge(pd.concat([pd.read_csv(f"data/cbb/lines_{s}.csv.gz") for s in range(2024, 2028)]), on="event_id")
    x["v2"] = x.event_id.map(pd.read_csv("data/cbb/preds_v2_all.csv.gz").set_index("event_id").cal_margin)
    x = x.dropna(subset=["close_spread", "v2"]); mae = lambda e: e.abs().mean()
    for s, y in x.groupby("season"):
        print(s, len(y), f"margin miss {mae(y.margin - y.pred_margin):.3f}, total {mae(y.total - y.pred_total):.3f}")
    print(f"2024-27, n {len(x)}: margin miss v3 {mae(x.margin - x.pred_margin):.3f}, v2 {mae(x.margin - x.v2):.3f}, open {mae(x.margin + x.open_spread):.3f}, "
          f"close {mae(x.margin + x.close_spread):.3f}; total v3 {mae(x.total - x.pred_total):.3f}, close {mae(x.total - x.close_total):.3f}")
