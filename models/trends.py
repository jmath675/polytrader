"""Team records against the closing line, for the dashboard's Team Trends tab: every NBA, NFL, NHL and CBB game with a saved line, whoever bet on it.
trader-bets.yml runs it daily.   python models/trends.py out.json"""
import json, sys
import numpy as np, pandas as pd

FIRST = 2019   # oldest season shown, by the year it ends (NFL: the year it starts, from 2018)
NFL_MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
COLS = ["won", "won_fav", "won_dog", "cov", "cov_fav", "cov_fav_home", "cov_fav_away", "cov_dog", "cov_dog_home", "cov_dog_away", "over", "over_home", "over_away"]   # neutral-court games count only in the totals


def frame(g, date, spread, total, fav=None):
    """One shape for every league. spread = the home side's line (-3.5 = favored by 3.5); fav = 1 if home is favored, -1 if away, 0 if neither."""
    f = -np.sign(spread) if fav is None else fav
    return pd.DataFrame(dict(season=g.season, date=date, home=g.home, away=g.away, neutral=g.neutral.astype(bool), hs=g.home_score, as_=g.away_score, spread=spread, total=total, fav=f))


def names(g, name="home"):
    """Team ids keep their latest name (Utah's NHL team changed its short name)."""
    n = g.sort_values("tip").groupby("home_id")[name].last()
    return g.assign(home=g.home_id.map(n), away=g.away_id.map(n)).dropna(subset=["home", "away"])


def nba():
    g = pd.read_csv("data/nba/games.csv.gz").merge(pd.read_csv("data/nba/lines_all.csv.gz").drop(columns="season").drop_duplicates("game_id"), on="game_id", how="left")
    new = pd.concat([pd.read_csv(f"data/nba/lines_{y}.csv.gz") for y in range(FIRST, int(g.season.max()) + 1)]).drop_duplicates("event_id").set_index("event_id")   # refreshed daily, unlike lines_all
    for c in ("close_spread", "close_total"): g[c] = g[c].fillna(g.game_id.map(new[c]))
    g = g[g.status.eq("STATUS_FINAL") & (g.season_type != 1) & (g.season >= FIRST)]
    top = g.home_id.value_counts().index[:30]
    g = names(g[g.home_id.isin(top) & g.away_id.isin(top)])
    return frame(g, g.tip, g.close_spread, g.close_total)


def nfl():
    from nfl.predict import SCHEDULE
    g = pd.read_csv(SCHEDULE)
    g = g[g.home_score.notna() & (g.season >= FIRST - 1)]
    g = g.assign(home=g.home_team.replace(NFL_MOVED), away=g.away_team.replace(NFL_MOVED), neutral=g.location.eq("Neutral"))
    return frame(g, g.gameday, -g.spread_line, g.total_line)


def nhl():
    """The spread is nearly always 1.5 goals, so the moneyline says who is favored."""
    g = pd.read_csv("data/nhl/games.csv.gz").merge(pd.read_csv("data/nhl/lines.csv.gz").drop_duplicates("event_id"), left_on="game_id", right_on="event_id", how="left")
    top = g.home_id.value_counts(); top = top[top >= 100].index   # drops All-Star and national teams
    g = names(g[g.home_id.isin(top) & g.away_id.isin(top)])
    p = lambda m: np.where(m < 0, -m / (100 - m), 100 / (100 + m))   # moneyline -> chance
    ml = np.sign(np.round(p(g.close_home_ml) - p(g.close_away_ml), 6))
    return frame(g, g.tip, g.close_spread, g.close_total, pd.Series(ml, g.index).fillna(-np.sign(g.close_spread)))


def cbb():
    h = pd.read_csv("data/cbb/hist_games.csv.gz").rename(columns={"game_id": "event_id", "date": "tip", "home_location": "home", "away_location": "away", "neutral_site": "neutral", "status_type_name": "status"})
    h = h[h.season.between(FIRST, 2023)].merge(pd.read_csv("data/cbb/hist_lines.csv.gz").drop(columns="season").drop_duplicates("event_id"), on="event_id", how="left")
    a, y = [h], 2024
    while True:
        try: g, l = pd.read_csv(f"data/cbb/espn_games_{y}.csv.gz"), pd.read_csv(f"data/cbb/lines_{y}.csv.gz")
        except FileNotFoundError: break
        a.append(g.drop_duplicates("event_id").assign(season=y).rename(columns={"date": "tip"}).merge(l.drop_duplicates("event_id"), on="event_id", how="left")); y += 1
    g = pd.concat(a); g = names(g[g.status.eq("STATUS_FINAL")])
    return frame(g, g.tip, g.close_spread, g.close_total)


def sides(g):
    """Two rows a game, one per team: won, covered and over as 1 / -1 / 0 (push) / NaN (no line)."""
    out = []
    for me, s in (("home", 1), ("away", -1)):
        m = s * (g.hs - g.as_)
        out.append(pd.DataFrame(dict(team=g[me], season=g.season, date=g.date, fav=s * g.fav, at=np.where(g.neutral, "", me), won=np.sign(m), cov=np.sign(m + s * g.spread), over=np.sign(g.hs + g.as_ - g.total))))
    return pd.concat(out).sort_values("date").reset_index(drop=True)


def rec(v):
    return [int((v == k).sum()) for k in (1, -1, 0)]


def record(d):
    f, u, h, a, c = d.fav == 1, d.fav == -1, d["at"] == "home", d["at"] == "away", d["cov"]
    return [rec(v) for v in (d.won, d.won[f], d.won[u], c, c[f], c[f & h], c[f & a], c[u], c[u & h], c[u & a], d.over, d.over[h], d.over[a])]


def hot(d, col, need):
    """Teams at 60%+ so far that season, after `need` graded games: [% that did it again next game, games]."""
    x = d[d[col].isin([1, -1])]; v = (x[col] == 1).astype(float); g = v.groupby([x.team, x.season])
    n = g.cumcount(); i = (n >= need) & ((g.cumsum() - v) / n.where(n > 0) >= .6)
    return [round(v[i].mean() * 100, 1), int(i.sum())]


def league(g, need, first_label):
    d = sides(g.dropna(subset=["spread", "total"])); last = int(d.season.max()); n = d[d.season == last].team.value_counts()
    keep = n[n >= max(3, n.median() / 3)].index   # CBB: drops non-Division I teams that only get a line now and then
    d = d[d.team.isin(keep)]
    return {"to": str(pd.to_datetime(g.date, utc=True, format="mixed").max().tz_convert("America/New_York").date()) if "T" in str(g.date.iloc[0]) else str(g.date.max()), "hot": {c: hot(d, c, need) for c in ("cov", "over")},
            "missing": {int(s): int(x.sum()) for s, x in (g.spread.isna() | g.total.isna()).groupby(g.season) if x.mean() > .02},
            "spans": {k: {t: record(x) for t, x in d[d.season >= a].groupby("team")} for k, a in (("This season", last), ("Last 3 seasons", last - 2), (first_label, 0))}}


if __name__ == "__main__":
    sys.path.insert(0, "models")
    out = {"cols": COLS, "leagues": {}}
    for k, f, need, lab in (("NBA", nba, 15, "Since 2018-19"), ("NFL", nfl, 5, "Since 2018"), ("NHL", nhl, 15, "Since 2023-24"), ("CBB", cbb, 10, "Since 2018-19")):
        x = out["leagues"][k] = league(f(), need, lab)
        print(k, len(x["spans"]["This season"]), "teams, through", x["to"], "| 60%+ teams, next game:", x["hot"], "| no line:", x["missing"])
    with open(sys.argv[1], "w") as fh: json.dump(out, fh, separators=(",", ":"), allow_nan=False)
