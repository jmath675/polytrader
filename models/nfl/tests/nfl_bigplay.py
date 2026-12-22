"""Do 25+ yard plays, air yards, completion %, yards after catch/contact, or how streaky a team is, help the NFL model or win bets?
Team stats use the last 10 games only. Model add-ons are sized on past seasons and scored as change in average miss.
Bets: direction and cut-off from seasons before 2017 (after contact: 2018-21), judged after. Worth having: 53%+ and p < .05 / rules.
Usage: python models/nfl/tests/nfl_bigplay.py   (rebuilding data/nfl/team_bigplay.csv.gz needs pyarrow, fsspec, aiohttp)"""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd
sys.path[:0] = ["models/nfl", "models/nfl/tests"]
import predict as N
from nfl_spots import BE, p_above
OUT = "data/nfl/team_bigplay.csv.gz"
# name: (numerator, denominator)
STATS = {"25+ yard plays": ("big", "plays"), "25+ yard passes": ("bigp", "att"), "air yards per throw": ("air", "att"), "completion %": ("comp", "att"),
         "completion % over expected": ("cpoe", "cpoe_n"), "yards after catch": ("yac", "comp"), "yards after contact": ("after", "carries")}


def pull(y):
    import fsspec
    k = ["game_id", "posteam"]
    cols = k + ["play_type", "yards_gained", "air_yards", "yards_after_catch", "complete_pass", "pass_attempt", "sack", "cpoe"]
    with fsspec.filesystem("http", block_size=1 << 20, client_kwargs={"trust_env": True}).open(f"{N.NV}/pbp/play_by_play_{y}.parquet") as f:
        p = pd.read_parquet(f, columns=cols)
    p = p[p.play_type.isin(["pass", "run"]) & (p.posteam.fillna("") != "")]
    a = (p.pass_attempt == 1) & (p.sack != 1); big = p.yards_gained >= 25
    t = p[k].assign(plays=1, big=big * 1, att=a * 1, bigp=(a & big) * 1, comp=(a & (p.complete_pass == 1)) * 1, air=p.air_yards.where(a),
                    yac=p.yards_after_catch.where(a & (p.complete_pass == 1)), cpoe=p.cpoe, cpoe_n=p.cpoe.notna() * 1)
    t = t.groupby(k).sum(min_count=1)
    if y >= 2018:
        c = pd.read_csv(f"{N.NV}/pfr_advstats/advstats_week_rush_{y}.csv", usecols=["game_id", "team", "carries", "rushing_yards_after_contact"])
        t = t.join(c.groupby(["game_id", "team"]).sum().set_axis(["carries", "after"], axis=1).rename_axis(k))
    return t.reset_index()


def games():
    """Every game with model and line, before week 16 of 2026 (kept unseen for February)."""
    g = pd.read_csv("data/nfl/games.csv.gz", parse_dates=["gameday"], low_memory=False).replace({"home_team": N.MOVED, "away_team": N.MOVED})
    g = g[g.result.notna() & g.spread_line.notna() & ~((g.season == 2026) & (g.week >= 16))].merge(pd.read_csv(N.QB_EXPECTED), "left", "game_id")
    g["indoor"] = (~g.roof.isin(["outdoors", "open"])).astype(float)
    g["mph"] = np.where(g.indoor == 1, 0.0, g.wind.fillna(N.CALM))
    qb = pd.read_csv(N.QB_HIST)
    for s in ("home", "away"): g[s + "_qb_exp"] = g[s + "_qb_exp"].fillna(g[s + "_qb_id"])
    g["home_qbv"], g["away_qbv"] = N.qb_values(g.assign(home_qb=g.home_qb_id, away_qb=g.away_qb_id), qb, g)
    g["home_qbx"], g["away_qbx"] = N.qb_values(g.assign(home_qb=g.home_qb_exp, away_qb=g.away_qb_exp), qb, g)
    return N.walk(g, 2002).sort_values(["gameday", "game_id"]).reset_index(drop=True)


def form(g, t, k=10):
    """z-scored offense and allowed rate of each side over its last k games, plus the spread of its results around the line."""
    L = pd.concat([pd.DataFrame({"i": g.index, "game_id": g.game_id, "team": g[s + "_team"], "opp": g[o + "_team"], "side": s, "season": g.season,
                                 "ats": sg * (g.result - g.spread_line), "ou": g.total - g.total_line}) for s, o, sg in (("home", "away", 1), ("away", "home", -1))])
    c = sorted({x for p in STATS.values() for x in p}); t = t.replace({"posteam": N.MOVED}).set_index(["game_id", "posteam"])[c]
    for tag, who in (("o", "team"), ("d", "opp")):
        L[[x + "_" + tag for x in c]] = t.reindex(pd.MultiIndex.from_frame(L[["game_id", who]])).values
    L = L.sort_values(["i", "side"]).reset_index(drop=True); by = L.groupby("team")
    r = by[[x + "_" + q for x in c for q in "od"]].transform(lambda v: v.shift().rolling(k, min_periods=5).sum())
    out = L[["i", "side"]].copy()
    for n, (a, b) in STATS.items():
        for q in "od":
            v = r[f"{a}_{q}"] / r[f"{b}_{q}"].where(lambda z: z > 0)
            m = v.groupby(L.season); out[f"{n} {q}"] = (v - m.transform("mean")) / m.transform("std")
    for n, col in (("swing", "ats"), ("total swing", "ou")):
        out[n] = by[col].transform(lambda v: v.shift().rolling(16, min_periods=10).std())
    game = L.big_o / L.plays_o
    out["big-play swing"] = game.groupby(L.team).transform(lambda v: v.shift().rolling(16, min_periods=10).std())
    p = out.pivot(index="i", columns="side"); return {n: (p[n]["home"].values, p[n]["away"].values) for n in out.columns[2:]}


def score(g, y, pred, v, old, new, centre):
    """Fit one coefficient on old games; change in average miss on new ones."""
    v = np.asarray(v, float); ok = ~np.isnan(v); e = (g[y] - g[pred]).values; A = np.c_[v, np.ones(len(v))] if centre else v[:, None]
    b = np.linalg.lstsq(A[ok & old], e[ok & old], rcond=None)[0]; q = A @ b - (e[ok & old].mean() if centre else 0)
    d = (abs(e - q) - abs(e))[ok & new]
    return b[0], d.mean(), d.mean() / d.std() * len(d) ** .5, len(d)


if __name__ == "__main__":
    if not os.path.exists(OUT):
        with ThreadPoolExecutor(4) as ex: pd.concat(ex.map(pull, range(1999, 2027))).round(2).to_csv(OUT, index=False)
    t = pd.read_csv(OUT); a = t.set_index(["game_id", "posteam"]).loc[("2023_01_DET_KC", "DET")]
    assert (a.att, a.comp) == (34, 22), a   # Goff's box score, 22 of 35 with a spike
    g = games(); F = form(g, t); s = g.season.values; rows, bets = [], []
    for n in STATS:
        (ho, ao), (hd, ad) = F[n + " o"], F[n + " d"]
        late = n == "yards after contact"; old = (s >= 2018) & (s <= 2021) if late else (s >= 2007) & (s <= 2016); new = s >= 2022 if late else s >= 2017
        S = {"offense": ho - ao, "defense allowed": hd - ad, "offense vs that defense": (ho + ad) - (ao + hd), "clash (o x d)": ho * ad - ao * hd}
        T = {"both offenses": ho + ao, "offenses + defenses": ho + ao + hd + ad, "clash (o x d)": ho * ad + ao * hd}
        for y, pred, line, D in (("result", "margin", "spread_line", S), ("total", "points", "total_line", T)):
            for k, v in D.items():
                rows.append((n, y, k, *score(g, y, pred, v, old, new, y == "total")))
                cut = np.nanquantile(abs(v[old]), .8); r = np.sign(v) * (g[y] - g[line]).values
                for who, m in (("", True), (" (dogs)", np.sign(v) != np.sign(g.spread_line)), ) if y == "result" else (("", True),):
                    x = (abs(v) >= cut) & (r != 0) & ~np.isnan(r) & m
                    w = r > 0; f = w[x & old].mean() < .5; w = ~w if f and not who else w
                    if who and f: x = (abs(v) >= cut) & (r != 0) & (np.sign(v) == np.sign(g.spread_line)); w = ~w   # fading: the dog is the other side
                    w = np.asarray(w); x = np.asarray(x); bets.append((("fade " if f else "") + f"{n}, {k}, {y}{who}", (x & old).sum(), w[x & old].mean(), (x & new).sum(), w[x & new].mean(), p_above(w[x & new].sum(), (x & new).sum())))
    R = pd.DataFrame(rows, columns="stat target use coef miss_change t n".split()); B = pd.DataFrame(bets, columns="rule n_old old n_new new p".split()).sort_values("p")
    print(f"model: {len(R)} add-ons, {((R.miss_change < -.02) & (R.t < -2)).sum()} help, best:"); print(R.sort_values("t").head(5).round(3).to_string(index=False))
    ok = (B.old > BE) & (B.new >= .53) & (B.p < .05 / len(B))
    print(f"bets: {len(B)} rules, {ok.sum()} pass, average {np.average(B.new, weights=B.n_new):.1%}, best:"); print(B.head(6).round(3).to_string(index=False))
    # swings: does a past swing predict how far results land from the line, and do dogs / alternate lines gain?
    miss = {"spread": abs(g.result - g.spread_line).values, "total": abs(g.total - g.total_line).values}; dog = -np.sign(g.spread_line).values * (g.result - g.spread_line).values
    for n, m in (("swing", "spread"), ("big-play swing", "spread"), ("25+ yard plays o", "spread"), ("air yards per throw o", "spread"), ("total swing", "total"), ("25+ yard plays o", "total")):
        v = F[n][0] + F[n][1]; ok = ~np.isnan(v) & ~np.isnan(miss[m]); lo, hi = np.quantile(v[ok], [.2, .8]); H, L_ = ok & (v >= hi), ok & (v <= lo); lab = f"{n} -> {m}"
        d = miss[m][H].mean() - miss[m][L_].mean(); se = (miss[m][H].var() / H.sum() + miss[m][L_].var() / L_.sum()) ** .5
        big = lambda q: (dog[q & (dog != 0)] > 10).mean()
        print(f"{lab:34s} miss high fifth {miss[m][H].mean():.2f}, low fifth {miss[m][L_].mean():.2f} (t {d / se:+.1f})" + (f"; dog covers high {(dog[H & (dog != 0)] > 0).mean():.1%} low {(dog[L_ & (dog != 0)] > 0).mean():.1%}; dog beats line by 10+ high {big(H):.1%} low {big(L_):.1%}" if m == "spread" else ""))
