"""NFL player props: expected receiving yards, receptions, rushing yards and passing yards, and the chance of reaching any line. No bets, no betting lines as inputs.
Expected value = weighted regression on the player's recent and longer-run production and workload, snap share, what the opponent allows his position,
workload of teammates who are out or just back, our own spread and offense numbers (independent.py, totals.py), wind and home field.
Chance = how often players with nearly the same expected value got there. Trained on even seasons 2014-2022 (snap counts start in 2013) with `train`;
odd seasons 2015-2021 are the test set (`test`). There are no old prop prices, so win rates come only from 2026 Polymarket US prices (`bench`).
Usage: python models/nfl/props.py train | test | bench | data"""
import glob, os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N, independent as I, totals as T

PLAYERS, PRICES = "data/nfl/player_games.csv.gz", "data/nfl/us_prices/*.csv.gz"
COLS = ["season", "week", "game_id", "team", "opponent_team", "player_id", "player_display_name", "position", "attempts", "completions", "passing_yards",
        "passing_tds", "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards", "receiving_tds"]
TRAIN, TEST = range(2014, 2023, 2), range(2015, 2022, 2)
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


def table(last):
    """One row per player and game with an offensive snap, 2012 on, zero-touch games included, plus our own game numbers."""
    d = pd.read_csv(PLAYERS, low_memory=False).query(f"2012 <= season <= {last}")
    g = I.history(last)
    seasons = range(2014, last + 1)
    ours = T.walk(g, seasons)[["game_id", "epa_sum", "mph"]].merge(I.walk(g, seasons)[["game_id", "pred"]], on="game_id")
    g = g[g.season >= 2012].merge(ours, on="game_id", how="left")
    side = lambda s, o, sign: g.assign(team=g[f"{s}_team"], opp=g[f"{o}_team"], home=float(s == "home"), margin=sign * g.pred)
    g = pd.concat([side("home", "away", 1), side("away", "home", -1)])[["game_id", "season", "week", "gameday", "team", "opp", "home", "margin", "epa_sum", "mph"]]
    s = pd.read_csv(I.DATA % "snaps", low_memory=False).replace({"team": N.MOVED}).query(f"season <= {last} and offense_pct > 0")
    s = s.merge(I.player_ids(), left_on="pfr_player_id", right_on="pfr_id").rename(columns={"gsis_id": "player_id"})
    s = s[["season", "week", "team", "player_id", "position", "offense_pct"]].drop_duplicates(["season", "week", "player_id"])
    d = d.drop(columns=["game_id", "opponent_team"]).merge(s, on=["season", "week", "team", "player_id"], how="outer", suffixes=("", "_s"))
    d["position"] = d.position.fillna(d.position_s).replace({"HB": "RB", "FB": "RB"})
    d = d[d.position.isin(["QB", "RB", "WR", "TE"])].drop(columns="position_s")
    d[COLS[8:]] = d[COLS[8:]].fillna(0)
    return d.merge(g, on=["season", "week", "team"]).sort_values(["gameday", "game_id", "player_id"], ignore_index=True)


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
    return f.assign(n=d.groupby("player_id").cumcount())


def setup(d):
    """Position averages, from training seasons only."""
    global PRIOR, ALLOWED
    t = d[d.season.isin(TRAIN)]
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
        f = features(d, stat); tr, te = rated(d, f, stat, TRAIN), rated(d, f, stat, seasons)
        mu, p = pd.Series(0.0, d.index), {}
        lines = {"receptions": [2, 3, 4, 5, 6], "passing_yards": [200, 225, 250, 275]}.get(stat, [20, 30, 40, 50, 60, 70, 80])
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


def bets():
    """Every rated 2026 prop with its price an hour before kickoff, our chance and the better side."""
    d = table(2026); setup(d)
    q = pd.concat(pd.read_csv(f).assign(game_id=os.path.basename(f)[:-7]) for f in glob.glob(PRICES))
    q = q[q.type.isin(KINDS)].rename(columns={f"l_{HOURS}": "yes", f"s_{HOURS}": "no"})[["game_id", "type", "title", "line", "won", "yes", "no"]]
    q = q[(q.game_id.str[5:7].astype(int) <= 15) & q.won.isin([0, 1])].dropna()
    clean = lambda s: s.str.lower().str.replace(r"[^a-z ]", "", regex=True).str.replace(r" (jr|sr|ii|iii|iv)$", "", regex=True).str.strip()
    q["key"] = clean(q.title.str.replace(r"\s\d+\+.*$", "", regex=True))
    d["key"] = clean(d.player_display_name.fillna(""))
    out = []
    for kind, stat in KINDS.items():
        f = features(d, stat); tr, te = rated(d, f, stat, TRAIN), rated(d, f, stat, [2026])
        model = Model(f[tr], d[stat][tr].values)
        x = d[te][["game_id", "week", "key", "player_id", stat]].rename(columns={stat: "actual"}).assign(mu=model.mean(f[te]))
        x = q[q.type == kind].merge(x, on=["game_id", "key"])
        out.append(x.assign(stat=stat, p=100 * model.chance(x.mu.values, x.line.values, stat != "receptions")))
    b = pd.concat(out, ignore_index=True)
    fee = lambda a: 6.95 * a / 100 * (1 - a / 100)
    over, under = b.p - b.yes - fee(b.yes), 100 - b.p - b.no - fee(b.no)
    b["side"] = np.where(over >= under, "yes", "no")
    b["ask"], b["edge"] = np.where(over >= under, b.yes, b.no), np.maximum(over, under)
    b["win"] = np.where(over >= under, b.won, 1 - b.won)
    b["profit"] = 100 * b.win - b.ask - fee(b.ask)   # cents per contract
    return b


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


if __name__ == "__main__":
    {"train": lambda: evaluate(TRAIN), "test": lambda: evaluate(TEST), "bench": bench, "data": data}[sys.argv[1]]()
