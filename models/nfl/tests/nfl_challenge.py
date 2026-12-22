"""Take each input out of the NFL model (or change its setting), refit the blend weights to the closing line on 2014-19, and compare.
+ = the model gets worse without it. Miss = vs the final score; to close = distance from the closing line, a less noisy yardstick.
Injury data starts in 2013, so 2003-13 is scored without it. Week 16 of 2026 on stays unseen.
Usage: python models/nfl/tests/nfl_challenge.py   (from another script: from nfl_challenge import games, run, compare)"""
import os, sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
sys.path.insert(0, "models/nfl")
import predict as N
CACHE = "/tmp/nfl_challenge.pkl"
ERAS = {"2003-13": (2003, 2013), "2014-19": (2014, 2019), "2020-26": (2020, 2026)}


def games():
    if os.path.exists(CACHE): return pd.read_pickle(CACHE)
    g = pd.read_csv("data/nfl/games.csv.gz", parse_dates=["gameday"], low_memory=False).replace({"home_team": N.MOVED, "away_team": N.MOVED})
    g = g[g.result.notna() & g.spread_line.notna() & g.total_line.notna() & ~((g.season == 2026) & (g.week >= 16))].merge(pd.read_csv(N.QB_EXPECTED), "left", "game_id")
    g["indoor"] = (~g.roof.isin(["outdoors", "open"])).astype(float)
    g["mph"] = np.where(g.indoor == 1, 0.0, g.wind.fillna(N.CALM))
    for s in ("home", "away"): g[s + "_qb_exp"] = g[s + "_qb_exp"].fillna(g[s + "_qb_id"])
    ids = pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")
    g["home_out"], g["away_out"] = N.missing(g, pd.read_csv("data/nfl/injuries.csv.gz"), pd.read_csv("data/nfl/snaps.csv.gz"), ids)
    g.to_pickle(CACHE)
    return g


def run(g, edit=None, const={}, own={}, mkt={}, use=("own", "mkt", "out"), start=2003):
    """Walk forward and return g with margin and points. edit(g) changes inputs after QB values are set, const sets predict.py constants,
    own / mkt = fit settings (lam, hl), use = which pieces go into the blend."""
    old = {k: getattr(N, k) for k in const}
    for k, v in const.items(): setattr(N, k, v)
    try:
        g, qb = g.copy(), pd.read_csv(N.QB_HIST)
        g["home_qbv"], g["away_qbv"] = N.qb_values(g.assign(home_qb=g.home_qb_id, away_qb=g.away_qb_id), qb, g)
        g["home_qbx"], g["away_qbx"] = N.qb_values(g.assign(home_qb=g.home_qb_exp, away_qb=g.away_qb_exp), qb, g)
        if edit: g = edit(g)
        lines, out = N.market(g), []
        for (s, _), te in g[g.season >= start].groupby(["season", "week"]):
            x, day = te.assign(home_qbv=te.home_qbx, away_qbv=te.away_qbx), te.gameday.min()
            (h, a), (mh, ma) = N.points(x, N.fit(g, day, s, **own)), N.points(x, N.fit(lines, day, s, **{**N.MARKET, **mkt}))
            out.append(te.assign(om=h - a, ot=h + a, mm=mh - ma, mt=mh + ma))
        g = pd.concat(out).sort_values("game_id").reset_index(drop=True)
    finally:
        for k, v in old.items(): setattr(N, k, v)
    fitw = g.season.between(2014, 2019)
    S = np.column_stack([v for k, v in (("own", g.om), ("mkt", g.mm), ("out", g.home_out - g.away_out)) if k in use])
    T = np.column_stack([v for k, v in (("own", g.ot), ("mkt", g.mt)) if k in use] + [np.ones(len(g))])
    ws, wt = (np.linalg.lstsq(X[fitw], y[fitw], rcond=None)[0] for X, y in ((S, g.spread_line), (T, g.total_line)))
    g.attrs["weights"] = ws.round(2), wt.round(2)
    return g.assign(margin=S @ ws, points=T @ wt)


def compare(base, new, only=None):
    """{(spread|total, era): (change in miss, t, change in distance to the close, t, games)}; only = optional mask of games on base."""
    out = {}
    for what, y, line, p in (("spread", base.result, base.spread_line, "margin"), ("total", base.total, base.total_line, "points")):
        for era, (a, b) in ERAS.items():
            k = base.season.between(a, b) & (True if only is None else only)
            if not k.any(): continue
            ds = [((z - new[p]).abs() - (z - base[p]).abs())[k] for z in (y, line)]
            out[what, era] = sum(((d.mean(), d.mean() / (d.std() / len(d) ** .5) if d.std() else 0.) for d in ds), ()) + (int(k.sum()),)
    return out


def zero(*cols): return lambda g: g.assign(**{c: 0.0 for c in cols})
QB = ("home_qbv", "away_qbv", "home_qbx", "away_qbx")
VARIANTS = {
    "no team ratings from results": dict(use=("mkt", "out")), "no market ratings": dict(use=("own", "out")),
    "no QB value": dict(edit=zero(*QB)), "no injuries": dict(use=("own", "mkt")),
    "no home field": dict(edit=lambda g: g.assign(location="Neutral")), "no indoor": dict(edit=zero("indoor")), "no wind": dict(edit=zero("mph")),
    "no offseason discount": dict(const=dict(OFFSEASON=1.0)), "no recency, results": dict(own=dict(hl=1e6)), "no recency, market": dict(mkt=dict(hl=1e6)),
    "no shrink, results": dict(own=dict(lam=1e-3)), "no shrink, market": dict(mkt=dict(lam=1e-3)),
    "QB: no fade of old games": dict(const=dict(QB_HL=1e6)), "QB: no shrink": dict(const=dict(K_SHRINK=1.0)), "QB: unknown = average": dict(const=dict(REPLACEMENT=0.0)),
    "QB: actual starter known": dict(edit=lambda g: g.assign(home_qbx=g.home_qbv, away_qbx=g.away_qbv)),
}


def one(name): return name, run(games(), **VARIANTS.get(name, {}))


def main():
    g = games(); base = run(g); print("weights", *base.attrs["weights"])
    for era, (a, b) in ERAS.items():
        k = base[base.season.between(a, b)]
        print(era, len(k), "spread miss %.3f close %.3f | total miss %.3f close %.3f" % tuple((x - y).abs().mean() for x, y in
              ((k.result, k.margin), (k.result, k.spread_line), (k.total, k.points), (k.total, k.total_line))))
    print("change in miss (t) / change in distance to close (t)")
    with ProcessPoolExecutor(4) as ex:
        for name, new in ex.map(one, VARIANTS):
            c = compare(base, new)
            for what in ("spread", "total"):
                print(f"{name:26.26} {what:6} " + "  ".join("%+.3f (%+.1f) / %+.3f (%+.1f)" % c[what, e][:4] for e in ERAS), new.attrs["weights"][what == "total"])


if __name__ == "__main__":
    main()
