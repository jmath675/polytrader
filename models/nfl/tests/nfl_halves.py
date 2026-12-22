"""First-half NFL model, scored on past seasons and on 2026 first-half prices (Polymarket US).
Model: the ratings in models/nfl/predict.py fit on first-half points instead of final scores. Settings and weights picked on 2014-19.
Fair value = the main lines' implied points, moved by what the first-half ratings add beyond the full-game ones ("extra").
Bar set before running: same as nfl_thin.py (+3c, t >= 2, both halves of the season up), and better than the main lines alone.
Usage: python models/nfl/tests/nfl_halves.py   (about 15 seconds)"""
import re, sys
import numpy as np, pandas as pd
sys.path[:0] = ["models/nfl/tests", "models/nfl"]
import nfl_thin as T, predict as N
LAM, HL = 12.0, 500.0   # best of 8 on 2014-19; all within 0.012 points
ols = lambda X, y: np.linalg.lstsq(X, y, rcond=None)[0]


def ratings():
    """One row per team and game since 2014: first-half points, closing implied points, and both models' expected points."""
    g, qb = N.load_games().merge(pd.read_csv(N.QB_EXPECTED), on="game_id"), pd.read_csv(N.QB_HIST)
    g.loc[(g.season == 2026) & (g.indoor == 0), "mph"] = N.CALM   # no recorded wind a day before kickoff
    for new, old in (("qbv", "qb_id"), ("qbx", "qb_exp")):
        g[f"home_{new}"], g[f"away_{new}"] = N.qb_values(g.assign(home_qb=g[f"home_{old}"], away_qb=g[f"away_{old}"]), qb, g)
    g = g.merge(pd.read_csv("data/nfl/half_scores.csv.gz").drop(columns="season"), on="game_id")
    full = N.walk(g)
    fit = N.fit
    N.fit = lambda done, asof, season, **_: fit(done, asof, season, lam=LAM, hl=HL)
    half = N.walk(g.assign(home_score=g.home_h1, away_score=g.away_h1)).set_index("game_id")
    N.fit = fit
    out = []
    for side, k in (("home", 1), ("away", -1)):
        out.append(pd.DataFrame({"game_id": full.game_id, "season": full.season, "team": full[side + "_team"], "pts": full[side + "_h1"], "close": (full.total_line + k * full.spread_line) / 2,
                                 "full": (full.t + k * full.m) / 2, "half": ((half.t + k * half.m) / 2).reindex(full.game_id).values}))
    d = pd.concat(out, ignore_index=True).dropna()
    b = np.polyfit(d.full[d.season <= 2019], d.half[d.season <= 2019], 1)
    d["extra"] = d.half - np.polyval(b, d.full)
    return d


def score(d):
    old, new = d.season <= 2019, d.season >= 2020
    err = {}
    for name, cols in (("closing line", ["close"]), ("full-game model", ["full"]), ("first-half model", ["half"]), ("closing line + extra", ["close", "extra"])):
        X = np.c_[d[cols], np.ones(len(d))]
        err[name] = abs(d.pts - X @ ols(X[old], d.pts[old]))
        z = (err[name] - err["closing line"])[new].groupby(d.game_id).mean()
        print(f"  {name:22s} misses a team's first half by {err[name][new].mean():.3f}" + ("" if name == "closing line" else f"  ({z.mean():+.3f}, t {z.mean() / z.std() * len(z) ** .5:+.1f})"))


def prices(d):
    hist = d[d.season < 2026]
    c = ols(np.c_[hist.close, hist.extra, np.ones(len(hist))], hist.pts)
    move = c[1] / c[0]   # implied full-game points that one point of extra is worth
    print(f"  weight on extra {c[1]:.2f}, on closing implied {c[0]:.2f}")
    now = d[d.season == 2026].set_index(["game_id", "team"])
    fairs = {"lines only": T.similar(hist.close.values, hist.pts.values, 1.0), "lines + extra": T.similar((hist.close + move * hist.extra).values, hist.pts.values, 1.0),
             "model only": T.similar(hist.half.values, hist.pts.values, 0.5)}
    m = T.load()
    for h in ("24", "3"):
        rows = []
        for gid, x in m.groupby("game_id"):
            tot, sp = T.main_line(x[x.type == "team_full_game_total"], h), T.main_line(x[x.type == "team_full_game_spread"], h)
            away, home = gid.split("_")[2:]
            if np.isnan(tot) or np.isnan(sp) or (gid, home) not in now.index: continue
            for r in x[x.type == "team_first_half_total"].itertuples():
                l, s, code = getattr(r, "l_" + h), getattr(r, "s_" + h), re.search(r"-tt1h-([a-z]+)-", r.slug)[1].upper()
                if not l + s <= 112: continue
                team = {"LAR": "LA", "WSH": "WAS", "JAC": "JAX"}.get(code, code)
                assert team in (away, home), (gid, code)
                imp, q = (tot + (sp if team == home else -sp)) / 2, now.loc[(gid, team)]
                rows.append((gid, l, s, r.won, fairs["lines only"](imp, r.line), fairs["lines + extra"](imp + move * q.extra, r.line), fairs["model only"](q.half, r.line)))
        b = pd.DataFrame(rows, columns=["game_id", "l", "s", "won", *fairs])
        mid = (b.l + 100 - b.s) / 200
        print(f"[{h}h] {len(b)} markets, {b.game_id.nunique()} games. Brier: price {((mid - b.won) ** 2).mean():.4f}, " + ", ".join(f"{f} {((b[f] - b.won) ** 2).mean():.4f}" for f in fairs))
        late = b.game_id.str[5:7].astype(int) >= 3
        for f in fairs:
            sides = []
            for cents, p, won in ((b.l, b[f], b.won), (b.s, 1 - b[f], 1 - b.won)):
                k = 100 * p - cents - 100 * T.FEE * cents / 100 * (1 - cents / 100) >= 6
                sides.append(pd.DataFrame({"game_id": b.game_id, "cents": cents, "won": won, "late": late})[k])
            x = pd.concat(sides)
            T.report(f"{f} 6c+ cheap, {h}h", x)
            T.report("   week 3 on", x[x.late])


if __name__ == "__main__":
    d = ratings()
    print(f"2020 on, {(d.season >= 2020).sum() // 2} games:"); score(d); prices(d)
