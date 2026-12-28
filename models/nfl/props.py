"""NFL player props: expected receiving yards, receptions, rushing yards and passing yards, and the chance of reaching any line. No bets, no betting lines as inputs.
Expected value = weighted regression on the player's recent and longer-run production and workload, snap share, what the opponent allows his position,
workload of teammates who are out or just back, our own spread and offense numbers (independent.py, totals.py), wind and home field.
Chance = how often players with nearly the same expected value got there. Trained on even seasons 2014-2022 with `train`; odd seasons 2015-2021 are the test set
(`test`). Passing yards rate expected starters only and also learn from even seasons 2000-2012; for the rest those seasons made it worse on the training
set, because games with no touches are only known since snap counts start in 2013. There are no old prop prices, so win rates come only from 2026 Polymarket US prices (`bench`).
Usage: python models/nfl/props.py train | test | bench | data   (no argument: next 8 days -> state/nfl_props.csv)"""
import glob, os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N, independent as I, totals as T

OUT, PLAYERS, PRICES = "state/nfl_props.csv", "data/nfl/player_games.csv.gz", "data/nfl/us_prices/*.csv.gz"
COLS = ["season", "week", "game_id", "team", "opponent_team", "player_id", "player_display_name", "position", "attempts", "completions", "passing_yards",
        "passing_tds", "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards", "receiving_tds"]
TRAIN, TEST = range(2014, 2023, 2), range(2015, 2022, 2)
LEARN = {"passing_yards": range(2000, 2023, 2)}   # seasons the weights come from, if not TRAIN
STATS = {"receiving_yards": ("targets", ["WR", "TE", "RB"], 12), "receptions": ("targets", ["WR", "TE", "RB"], 1.2),   # workload column, positions, least average to be rated
         "rushing_yards": ("carries", ["RB", "QB", "WR"], 10), "passing_yards": ("attempts", ["QB"], 120)}
FEATS = ["recent", "long", "work_recent", "work_long", "eff", "snap", "opp", "out", "back", "margin", "offense", "wind", "home"]
NEAR = 1500   # training games with the closest expected value used for a chance


def games(season):
    d = pd.read_csv(f"{N.NV}/stats_player/stats_player_week_{season}.csv", usecols=COLS, low_memory=False)
    return d[(d.attempts + d.carries + d.targets) > 0].replace({"team": N.MOVED, "opponent_team": N.MOVED})


def data():
    with ThreadPoolExecutor(4) as ex:
        d = pd.concat(ex.map(games, range(1999, 2027)))
    d[(d.season < 2026) | (d.week <= 15)][COLS].to_csv(PLAYERS, index=False)


def table(last, new=None):
    """One row per player and game with an offensive snap, 1999 on, zero-touch games included from 2013, plus our own game numbers.
    new = (this season's player games, snaps, prepared games with the upcoming ones and their predictions, players expected to play) for a live run."""
    d = pd.read_csv(PLAYERS, low_memory=False).query(f"1999 <= season <= {last}")
    g = I.history(last)
    s = pd.read_csv(I.DATA % "snaps", low_memory=False).query(f"season <= {last}")
    seasons = range(2000, last + 1)
    ours = T.walk(g, seasons)[["game_id", "epa_sum", "mph"]].merge(I.walk(g, seasons)[["game_id", "pred"]], on="game_id")
    g = g.merge(ours, on="game_id", how="left")
    if new:
        d, s, g = pd.concat([d, new[0]]), pd.concat([s, new[1]]), pd.concat([g, new[2]], ignore_index=True)
    side = lambda s, o, sign: g.assign(team=g[f"{s}_team"], qb=g[f"{s}_qb_exp"], opp=g[f"{o}_team"], home=float(s == "home"), margin=sign * g.pred)
    g = pd.concat([side("home", "away", 1), side("away", "home", -1)])[["game_id", "season", "week", "gameday", "team", "qb", "opp", "home", "margin", "epa_sum", "mph"]]
    s = s.replace({"team": N.MOVED}).query("offense_pct > 0")
    s = s.merge(I.player_ids(), left_on="pfr_player_id", right_on="pfr_id").rename(columns={"gsis_id": "player_id"})
    s = s[["season", "week", "team", "player_id", "position", "offense_pct"]].drop_duplicates(["season", "week", "player_id"])
    d = d.drop(columns=["game_id", "opponent_team"]).merge(s, on=["season", "week", "team", "player_id"], how="outer", suffixes=("", "_s"))
    if new:
        d = pd.concat([d, new[3]], ignore_index=True)
    d["position"] = d.position.fillna(d.position_s).replace({"HB": "RB", "FB": "RB"})
    d = d[d.position.isin(["QB", "RB", "WR", "TE"])].drop(columns="position_s")
    d[COLS[8:]] = d[COLS[8:]].fillna(0)
    d.loc[(d.season < 2013) & (d.position == "QB"), "offense_pct"] = 0.95   # no snap counts yet; only starting QBs use those seasons
    d = d.merge(g, on=["season", "week", "team"])
    return d.assign(start=d.player_id == d.qb).sort_values(["gameday", "game_id", "player_id"], ignore_index=True)


def past(d, key, col, hl, k, prior):
    """Mean of earlier games (half-life hl games), pulled toward prior as if by k games."""
    q, r = d.groupby(key, sort=False)[col], 0.5 ** (1 / hl)
    m = q.transform(lambda x: x.ewm(halflife=hl).mean().shift()).fillna(0)
    w = (1 - r ** q.cumcount()) / (1 - r)
    return (m * w + k * prior) / (w + k)


def absences(d, work):
    """(expected workload of teammates who played the last game but not this one, same for those just back, player's share of the workload)"""
    key, no = ["season", "team", "player_id"], ["season", "team", "no"]
    x = d[["game_id", "season", "team", "player_id"]].assign(v=work)
    t = x.drop_duplicates(["game_id", "team"])[["season", "team", "game_id"]].copy()
    t["no"] = t.groupby(["season", "team"]).cumcount()
    x = x.merge(t, on=["season", "team", "game_id"])
    here = x[key + ["no"]].assign(here=1)
    was = x[key + ["no", "v"]].assign(no=x.no + 1).merge(here, on=key + ["no"], how="left")
    new = x[key + ["no", "v"]].merge(here.assign(no=here.no + 1), on=key + ["no"], how="left")
    out, back = was[was.here.isna()].groupby(no).v.sum(), new[new.here.isna() & (new.no > 0)].groupby(no).v.sum()
    i = pd.MultiIndex.from_frame(x[no])
    return out.reindex(i).fillna(0).values, back.reindex(i).fillna(0).values, (x.v / x.groupby(no).v.transform("sum").clip(lower=1)).values


def features(d, stat):
    if stat == "passing_yards":   # relief appearances say little about a start: use the expected starter's games only
        return numbers(d[d.start].reset_index(), stat).set_index("index").reindex(d.index)
    return numbers(d, stat)


def numbers(d, stat):
    vol, _, _ = STATS[stat]
    prior = lambda c: d.position.map(PRIOR[c])
    f = pd.DataFrame(index=d.index)
    f["recent"], f["long"] = past(d, "player_id", stat, 3, 1, prior(stat) / 2), past(d, "player_id", stat, 12, 1, prior(stat) / 2)
    f["work_recent"], f["work_long"] = past(d, "player_id", vol, 3, 1, prior(vol) / 2), past(d, "player_id", vol, 12, 1, prior(vol) / 2)
    per = past(d, "player_id", stat, 25, 6, prior(stat)) / past(d, "player_id", vol, 25, 6, prior(vol)).clip(lower=0.1)
    f["eff"] = (f.work_recent + f.work_long) / 2 * per
    f["snap"] = past(d.assign(sh=d.offense_pct.fillna(0)), "player_id", "sh", 3, 0.5, 0.3)
    t = d.groupby(["game_id", "gameday", "season", "opp", "position"], as_index=False)[stat].sum().sort_values("gameday", ignore_index=True)
    mean = t.position.map(ALLOWED[stat])
    t["allowed"] = past(t.assign(rel=t[stat] / mean.clip(lower=1)), ["opp", "position"], "rel", 10, 6, 1.0)
    f["opp"] = (d[["game_id", "opp", "position"]].merge(t, on=["game_id", "opp", "position"], how="left").allowed.values - 1) * f.long
    f["out"] = f["back"] = 0.0
    if vol != "attempts":
        pool = d.position.isin(["RB"] if vol == "carries" else ["WR", "TE", "RB"])
        out, back, share = absences(d[pool], f.work_long[pool].values)
        f.loc[pool, "out"], f.loc[pool, "back"] = out * share * per[pool], back * share * per[pool]
    f["margin"], f["offense"], f["wind"], f["home"] = d.margin.fillna(0) * f.long, d.epa_sum.fillna(0) * f.long, d.mph.fillna(0) * f.long, d.home * f.long
    return f.assign(n=d.groupby("player_id").cumcount(), **({"index": d["index"]} if "index" in d else {}))


def setup(d):
    """Position averages, from training seasons only."""
    global PRIOR, ALLOWED
    t = d[d.season.isin(TRAIN) & ((d.position != "QB") | d.start)]
    PRIOR = {c: t.groupby("position")[c].mean() for c in set(STATS) | {v[0] for v in STATS.values()}}
    ALLOWED = {c: t.groupby(["game_id", "opp", "position"])[c].sum().groupby("position").mean() for c in STATS}


class Model:
    def __init__(self, f, y):
        w = 1 / np.sqrt(f.long.values)   # bigger averages are noisier
        self.b = np.linalg.lstsq(self.x(f) * w[:, None], y * w, rcond=None)[0]
        mu = self.mean(f)
        o = np.argsort(mu)
        self.mu, self.y = mu[o], y[o]

    def x(self, f):
        return np.c_[f[FEATS].values, np.ones(len(f))]

    def mean(self, f):
        return np.maximum(self.x(f) @ self.b, 0.1)

    def chance(self, mu, line, scale=True):
        """P(at least line). scale = stretch the similar games to this exact mean (yards); counts are used as they are."""
        i = np.clip(np.searchsorted(self.mu, mu) - NEAR // 2, 0, max(len(self.mu) - NEAR, 0))
        out = np.empty(len(i))
        for k, (a, m, l) in enumerate(zip(i, mu, line)):
            y = self.y[a:a + NEAR]
            out[k] = ((y * m / self.mu[a:a + NEAR].clip(1) if scale else y) >= l - 1e-9).mean()
        return out


def rated(d, f, stat, seasons):
    _, pos, least = STATS[stat]
    return d.season.isin(seasons) & d.position.isin(pos) & (f.long >= least) & (f.n >= 3)


def evaluate(seasons):
    """Accuracy, and how often lines set at our own 30/50/70% chances came in. Training seasons are scored with weights from the other seasons."""
    d = table(max(max(seasons), max(TRAIN))); setup(d)
    for stat in STATS:
        f = features(d, stat); tr, te = rated(d, f, stat, LEARN.get(stat, TRAIN)), rated(d, f, stat, seasons)
        mu, p = pd.Series(0.0, d.index), {}
        lines = {"receptions": [2, 3, 4, 5, 6], "passing_yards": [175, 200, 225, 250, 275, 300]}.get(stat, [20, 30, 40, 50, 60, 70, 80])
        got = []
        for s in seasons:
            m, k = te & (d.season == s), tr & (d.season != s)
            model = Model(f[k], d[stat][k].values); mu[m] = model.mean(f[m])
            for l in lines:
                q = model.chance(mu[m].values, np.full(m.sum(), l), stat != "receptions"); got.append(np.c_[q, d[stat][m] >= l])
        got = np.concatenate(got); b = np.digitize(got[:, 0], [.2, .4, .6, .8])
        print(f"{stat}: {te.sum()} games, avg miss {abs(d[stat] - mu)[te].mean():.2f} (long-run average {abs(d[stat] - f.long)[te].mean():.2f}); chance said -> came in:",
              " ".join(f"{got[b == j, 0].mean():.0%}->{got[b == j, 1].mean():.0%}" for j in range(5)))


KINDS = {f"player_{k}": k for k in STATS}
EDGE, MAX_SUM, ASKS, HOURS = 5.0, 106.0, (15.0, 85.0), "1"   # cents over price and fee, widest sum of both asks, price range, hours before kickoff


def us_prices():
    q = pd.concat(pd.read_csv(f).assign(game_id=os.path.basename(f)[:-7]) for f in glob.glob(PRICES))
    q = q[q.type.isin(KINDS)].rename(columns={f"l_{HOURS}": "yes", f"s_{HOURS}": "no"})[["game_id", "type", "title", "line", "won", "yes", "no"]]
    q = q[(q.game_id.str[5:7].astype(int) <= 15) & q.won.isin([0, 1])].dropna()
    return q.assign(name=q.title.str.replace(r"\s\d+\+.*$", "", regex=True))


def kalshi_prices(path="data/nfl/kalshi_props_2025.csv.gz"):
    q = pd.read_csv(path); q = q[q.result.isin(["yes", "no"])].dropna(subset=["bid_1", "ask_1", "strike"])
    kind = q.series.map(dict(KXNFLRECYDS="receiving_yards", KXNFLREC="receptions", KXNFLRSHYDS="rushing_yards", KXNFLPASSYDS="passing_yards"))
    return pd.DataFrame(dict(game_id=q.game_id, type=kind.map({v: k for k, v in KINDS.items()}), line=q.strike + .5, won=(q.result == "yes") * 1,
                             yes=100 * q.ask_1, no=100 - 100 * q.bid_1, name=q.title.str.replace(r"(: | records )\d+\+.*$", "", regex=True)))


def bets(season=2026, q=None, rate=6.95):
    """Every rated prop with its price an hour before kickoff, our chance and the better side."""
    d = table(season); setup(d); q = us_prices() if q is None else q
    clean = lambda s: s.str.lower().str.replace(r"[^a-z ]", "", regex=True).str.replace(r" (jr|sr|ii|iii|iv)$", "", regex=True).str.strip()
    q["key"] = clean(q.name)
    d["key"] = clean(d.player_display_name.fillna(""))
    out = []
    for kind, stat in KINDS.items():
        f = features(d, stat); tr, te = rated(d, f, stat, LEARN.get(stat, TRAIN)), rated(d, f, stat, [season])
        model = Model(f[tr], d[stat][tr].values)
        x = d[te][["game_id", "week", "key", "player_id", stat]].rename(columns={stat: "actual"}).assign(mu=model.mean(f[te]))
        x = q[q.type == kind].merge(x, on=["game_id", "key"])
        out.append(x.assign(stat=stat, p=100 * model.chance(x.mu.values, x.line.values, stat != "receptions")))
    b = pd.concat(out, ignore_index=True)
    fee = lambda a: rate * a / 100 * (1 - a / 100)
    over, under = b.p - b.yes - fee(b.yes), 100 - b.p - b.no - fee(b.no)
    b["side"] = np.where(over >= under, "yes", "no")
    b["ask"], b["edge"] = np.where(over >= under, b.yes, b.no), np.maximum(over, under)
    b["win"] = np.where(over >= under, b.won, 1 - b.won)
    b["profit"] = 100 * b.win - b.ask - fee(b.ask)   # cents per contract
    return b


def overs():
    """The overs rule, fixed Dec 28 before any 2025 prop price was scored: Kalshi's price an hour before kickoff plus 1c, 5c+ edge after fees."""
    b = bets(2025, kalshi_prices(), 7.0); b = b[b.yes + b.no <= MAX_SUM]
    print(len(b), "priced props,", b.game_id.nunique(), "games, result agrees with the box score:", f"{((b.actual >= b.line) == (b.won == 1)).mean():.1%}")
    for more in (1, 0, 2):
        x = b[b.side == "yes"].copy(); x["edge"] -= more; x["ask"] += more
        x["profit"] = 100 * x.win - x.ask - 7 * x.ask / 100 * (1 - x.ask / 100)
        x = x[(x.edge >= EDGE) & x.ask.between(*ASKS)].sort_values("edge", ascending=False).drop_duplicates(["game_id", "player_id", "stat"])
        g = x.groupby("game_id").profit.sum()
        print(f"overs, paying {more}c more: {len(x)} bets, won {x.win.mean():.1%} at {x.ask.mean():.1f}c, return {g.sum() / x.ask.sum():+.1%} +- {g.std() * len(g) ** .5 / x.ask.sum():.1%}")


def bench():
    b = bets()
    b = b[b.yes + b.no <= MAX_SUM]
    print(len(b), "priced props, result agrees with the box score:", f"{((b.actual >= b.line) == (b.won == 1)).mean():.1%}")
    main = b.assign(d=abs(b.yes - b.no)).sort_values("d").drop_duplicates(["game_id", "player_id", "stat"])   # the line closest to even money
    pick = b[(b.edge >= EDGE) & b.ask.between(*ASKS)].sort_values("edge", ascending=False).drop_duplicates(["game_id", "player_id", "stat"])
    for name, x in (("even-money line, our side", main), (f"rule: edge {EDGE:g}c+", pick)):
        for stat, y in [("all", x), *x.groupby("stat")]:
            se = y.groupby("game_id").profit.sum().std() * y.game_id.nunique() ** .5 / y.ask.sum()   # props in one game move together
            print(f"{name}, {stat}: {len(y)} bets, won {y.win.mean():.1%}, avg price {y.ask.mean():.1f}c, return after fees {y.profit.sum() / y.ask.sum():+.1%} +- {se:.1%}")
    return b


def expected(d, g, up, ir, inj):
    """Players likely to play in each upcoming game: had a snap in one of the team's last 2 games and are not Out, Doubtful or on injured reserve."""
    bad = pd.concat([inj[inj.report_status.isin(["Out", "Doubtful"])], ir])[["season", "week", "gsis_id"]]
    rows = []
    for x in up.itertuples():
        out = set(bad[(bad.season == x.season) & (bad.week == x.week)].gsis_id)
        for t, qb in ((x.home_team, x.home_exp), (x.away_team, x.away_exp)):
            p = d[(d.team == t) & (d.season == x.season)].sort_values("week")
            p = p[p.week.isin(p.week.unique()[-2:])].drop_duplicates("player_id", keep="last")
            p = p[~p.player_id.isin(out) & ((p.position != "QB") | (p.player_id == qb))]
            rows.append(p[["player_id", "player_display_name", "position"]].assign(season=x.season, week=x.week, team=t))
    return pd.concat(rows)


def main():
    """Expected values for the next 8 days -> state/nfl_props.csv."""
    now = pd.Timestamp.now(tz="UTC")
    got = I.live(now)
    if got is None:
        print("no games in the next 8 days"); return
    g, up, ir, inj, snaps = got
    season, day = int(up.season.max()), now.tz_localize(None).normalize() + pd.Timedelta(days=1)
    done = g[g.result.notna()]
    nxt = I.predict(g.loc[up.index].assign(start=up.start), done, day, season)[0]
    nxt = T.inputs(N.add_weather(nxt, now), done, day, season)
    gone = T.walk(g, [season])[["game_id", "epa_sum", "mph"]].merge(I.walk(g, [season])[["game_id", "pred"]], on="game_id")
    this = pd.concat([done[done.season == season].merge(gone, on="game_id"), nxt], ignore_index=True)
    played, snaps = games(season), snaps[snaps.season == season]
    this = this.assign(home_qb_exp=this.home_exp, away_qb_exp=this.away_exp)
    who = snaps[snaps.offense_pct > 0].replace({"team": N.MOVED}).merge(I.player_ids(), left_on="pfr_player_id", right_on="pfr_id").rename(columns={"gsis_id": "player_id", "player": "player_display_name"})
    who = who.assign(position=who.position.replace({"HB": "RB", "FB": "RB"}))
    d = table(season - 1, (played, snaps, this, expected(who, g, nxt, ir, inj)))
    setup(d)
    out = []
    for stat in STATS:
        f = features(d, stat)
        tr, te = rated(d, f, stat, LEARN.get(stat, TRAIN)), rated(d, f, stat, [season]) & d.game_id.isin(nxt.game_id)
        m = Model(f[tr], d[stat][tr].values)
        x = d[te][["game_id", "team", "player_display_name", "position"]].assign(stat=stat, expected=m.mean(f[te]))
        grid = np.arange(1, 13) if stat == "receptions" else np.arange(0.5, 420, 5 if stat != "passing_yards" else 10)
        p = np.array([m.chance(x.expected.values, np.full(len(x), l), stat != "receptions") for l in grid])
        x["even_line"] = [grid[max((q >= 0.5).sum() - 1, 0)] for q in p.T]   # highest line reached at least half the time
        out.append(x)
    out = pd.concat(out).sort_values(["game_id", "stat", "expected"], ascending=[True, True, False])
    out.assign(expected=out.expected.round(1)).to_csv(OUT, index=False)
    print(len(out), "projections for", out.game_id.nunique(), "games")


if __name__ == "__main__":
    {"train": lambda: evaluate(TRAIN), "test": lambda: evaluate(TEST), "bench": bench, "overs": overs, "data": data}.get(" ".join(sys.argv[1:]), main)()
