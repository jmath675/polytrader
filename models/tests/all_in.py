"""One formula with every saved variable at once: does it miss by less than the live model, or make money? Both sports, spreads and totals.
Every team stat gets an opponent-adjusted offense and defense rating (long and recent = hot streak), then matchups: offense x the defense it faces.
  linear    weight on every rating, hot streak and situation          clash   + each offense stat x the same defense stat
  cross     + every offense stat x every defense stat                 trees   boosted trees find any other combination
  all       average of the four
Learned on earlier seasons only, scored on the next one. Ridge strength is picked inside the training seasons. NFL stops at week 15 of 2026.
Targets: result and closing line (added to the live model), and result minus closing line (can it beat the close?).
Bars set before running. Accuracy: miss 0.02+ lower, t <= -2, better in every block. Sportsbook close: 51.7%+ and p < .05 / tests on the
fifth of games it likes most. Polymarket US: +2c a bet after ask and fee, t >= 2, 100+ bets, both halves positive.
Usage: python models/tests/all_in.py nfl|cbb   (needs scikit-learn)"""
import os, sys, tempfile
for v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"): os.environ.setdefault(v, "1")   # one core per job, four jobs at once
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor as Trees
sys.path[:0] = ["models/nfl/tests", "models/cbb/tests", "models/nfl", "models/cbb"]
KINDS, ALPHAS = ["linear", "clash", "cross", "trees", "all"], [.03, .1, .3, 1, 3, 10, 100]


def rate(home, away, neutral, day, y, half_life, lam, prior=None, end_only=False):
    """Off/def ratings of both teams before each day's games: games x (home off, home def, away off, away def) x stats, and the last ratings.
    y = games x (home, away) x stats, centred; NaN = not known, counts as average. Only earlier days are used."""
    teams = pd.Index(sorted(set(home) | set(away) | set(prior or {}))); n, m = len(teams), len(home)
    hi, ai, r = teams.get_indexer(home), teams.get_indexer(away), np.arange(m); P = 2 * n + 2
    X = np.zeros((2, m, P)); X[0, r, hi] = X[1, r, ai] = 1; X[0, r, n + ai] = X[1, r, n + hi] = -1; X[:, :, -2] = 1; X[0, :, -1] = ~np.asarray(neutral, bool)
    pen, pr = np.full(P, float(lam)), np.zeros((P, y.shape[2])); pen[-2:] = 1
    for t, v in (prior or {}).items(): pr[[teams.get_loc(t), n + teams.get_loc(t)]] = v
    known, y = np.isfinite(y).any(axis=(1, 2)), np.nan_to_num(y); A, b, out = np.zeros((P, P)), np.zeros(pr.shape), np.zeros((m, 4, y.shape[2]))
    last, new = None, None
    for d in np.unique(day):
        if new is not None:
            for s in (0, 1): A += X[s, new].T @ X[s, new]; b += X[s, new].T @ y[new, s]
            f = .5 ** ((d - last) / half_life); A *= f; b *= f
        k = day == d
        if not end_only:
            beta = np.linalg.solve(A + np.diag(pen), b + pen[:, None] * pr)
            out[k] = np.stack([beta[hi[k]], beta[n + hi[k]], beta[ai[k]], beta[n + ai[k]]], axis=1)
        last, new = d, k & known
    for s in (0, 1): A += X[s, new].T @ X[s, new]; b += X[s, new].T @ y[new, s]
    beta = np.linalg.solve(A + np.diag(pen), b + pen[:, None] * pr)
    return out, {t: beta[[k, n + k]] for k, t in enumerate(teams)}


def columns(long, hot, names, sign):
    """Rating columns for spreads (sign -1: home minus away) or totals (+1): {group: DataFrame}."""
    (ho, hd, ao, ad), hot = long.transpose(1, 0, 2), (hot - long).transpose(1, 0, 2)
    lin = {f"{q}{s}": v[:, i] for i, s in enumerate(names) for q, v in (("off ", ho + sign * ao), ("def ", hd + sign * ad), ("hot off ", hot[0] + sign * hot[2]), ("hot def ", hot[1] + sign * hot[3]))}
    x = ho[:, :, None] * ad[:, None] + sign * ao[:, :, None] * hd[:, None]
    pair = {(i, j): x[:, i, j] for i in range(len(names)) for j in range(len(names))}
    return pd.DataFrame(lin), pd.DataFrame({f"{names[i]} x {names[i]}": pair[i, i] for i in range(len(names))}), pd.DataFrame({f"{names[i]} x opp {names[j]}": v for (i, j), v in pair.items() if i != j})


class Ridge:
    """Standardised columns, unpenalised average, strength picked on four blocks of the training games in time order."""
    def __init__(self, X, y):
        self.m, self.s = X.mean(0), X.std(0) + 1e-9; Z = (X - self.m) / self.s; f = np.arange(len(y)) * 4 // len(y)
        def solve(k, alphas):
            z, a = Z[k], y[k].mean(); v, U = np.linalg.eigh(z.T @ z); q = U.T @ (z.T @ (y[k] - a))
            return [(U @ (q / (v + c * k.sum())), a) for c in alphas]
        err = sum(np.array([((y[f == i] - a - Z[f == i] @ w) ** 2).sum() for w, a in solve(f != i, ALPHAS)]) for i in range(4))
        self.alpha = ALPHAS[int(err.argmin())]; self.w, self.a = solve(f >= 0, [self.alpha])[0]
    def predict(self, X): return self.a + (X - self.m) / self.s @ self.w


CUT = {"linear": lambda g: g[0], "clash": lambda g: np.hstack(g[:2]), "cross": lambda g: np.hstack(g)}


class Learn:
    """G = (linear, clash, cross) columns. predict takes the same three tables and gives {kind: forecast}."""
    def __init__(self, G, y):
        self.fit = {k: Ridge(c(G), y) for k, c in CUT.items()}
        self.trees = [Trees(max_depth=4, learning_rate=.03, max_iter=150, min_samples_leaf=max(40, len(y) // 60), l2_regularization=20, max_features=.3, random_state=i).fit(CUT["clash"](G), y) for i in range(3)]
    def predict(self, g):
        out = {k: f.predict(CUT[k](g)) for k, f in self.fit.items()}; out["trees"] = np.mean([t.predict(CUT["clash"](g)) for t in self.trees], axis=0)
        return out | {"all": np.mean(list(out.values()), axis=0)}


def job(j):
    u, goal, a, b = j; g, y = JOB[u, goal]
    f = Learn([x[a] for x in g], y[a])
    return f, f.predict([x[b] for x in g])


def tstat(x, day):
    s = (x - x.mean()).groupby(np.asarray(day)).sum(); return x.mean() * len(x) / (s ** 2).sum() ** .5


def run(d, F, tests, blocks, start):
    """d: season, day, and per target u ('' spread, '_t' total) base, close, res. F[u] = (linear, clash, cross). Returns d with forecasts, and the beat-the-close learners."""
    from nfl_spots import p_above
    global JOB    # set before the pool starts, so workers inherit it
    acc, bet, keep, JOB, jobs = [], [], {}, {}, []
    for u in ("", "_t"):
        G = [x.to_numpy(float) for x in F[u]]; line = np.c_[(d["base" + u] - d["close" + u]), d["close" + u]]; lined = d["close" + u].notna().to_numpy()
        for goal in ("result", "close", "beat"):
            y = {"result": d["res" + u] - d["base" + u], "close": d["close" + u] - d["base" + u], "beat": d["res" + u] - d["close" + u]}[goal].to_numpy()
            JOB[u, goal] = [np.hstack([G[0], line]), *G[1:]] if goal == "beat" else G, y
            for k in KINDS: d[f"{goal}_{k}{u}"] = np.nan
            for s in tests:
                now = (d.season == s).to_numpy()
                jobs.append((u, goal, d.season.between(start, s - 1).to_numpy() & np.isfinite(y) & lined, now & lined if goal == "beat" else now))
    with ProcessPoolExecutor(4) as ex:
        for (u, goal, a, b), (f, out) in zip(jobs, ex.map(job, jobs)):
            for k, v in out.items(): d.loc[b, f"{goal}_{k}{u}"] = v + (0 if goal == "beat" else d.loc[b, "base" + u])
            keep[goal + u] = f    # the last season's
    for u in ("", "_t"):
        z = d[d.season.isin(tests) & d["close" + u].notna()]; e0, ec = (z["res" + u] - z["base" + u]).abs(), (z["res" + u] - z["close" + u]).abs()
        for goal in ("result", "close"):
            for k in KINDS:
                x = (z["res" + u] - z[f"{goal}_{k}{u}"]).abs() - e0; by = [x[z.season.isin(b)].mean() for b in blocks]
                acc.append(("total" if u else "spread", goal, k, len(x), e0.mean(), ec.mean(), x.mean(), tstat(x, z.day), *by, x.mean() <= -.02 and tstat(x, z.day) <= -2 and max(by) < 0))
        for goal in ("result", "close", "beat"):
            for k in KINDS:
                v = z[f"{goal}_{k}{u}"] - (0 if goal == "beat" else z["close" + u]); r = (z["res" + u] - z["close" + u]) * np.sign(v)
                q = (v.abs() >= v.abs().quantile(.8)) & (r != 0); w = r[q] > 0
                bet.append(("total" if u else "spread", goal, k, len(w), w.mean(), p_above(w.sum(), len(w)), *[w[z.season[q].isin(b)].mean() for b in blocks]))
    A = pd.DataFrame(acc, columns=["bet", "learns", "kind", "n", "live", "closeline", "change", "t", *[f"b{i}" for i in range(len(blocks))], "ok"])
    B = pd.DataFrame(bet, columns=["bet", "learns", "kind", "n", "win", "p", *[f"b{i}" for i in range(len(blocks))]])
    print(f"accuracy: {A.ok.sum()} of {len(A)} pass"); print(A.round(3).to_string(index=False))
    print(f"vs sportsbook close: {((B.win >= .517) & (B.p < .05 / len(B))).sum()} of {len(B)} pass, average {np.average(B.win, weights=B.n):.1%}"); print(B.sort_values("p").head(5).round(3).to_string(index=False))
    for u in ("", "_t"):
        f = keep["result" + u].fit["linear"]; w = pd.Series(f.w, F[u][0].columns); print("biggest weights,", "total" if u else "spread", f"(strength {f.alpha}):", ", ".join(f"{k} {w[k]:+.2f}" for k in w.abs().nlargest(8).index))
    return d, keep


def us(x_at, hours, d, F, keep, W, C):
    """Bets at real Polymarket US prices. x_at(h) = main lines with mkt, res, row (index into d) and sign (listed team is home = 1), type."""
    rows = []
    for h in hours:
        z = x_at(h)
        for u, kind in (("", "full_game_spread"), ("_t", "full_game_total")):
            x = z[z.type == kind].reset_index(drop=True); s = x.sign if not u else 1; i = x.row.to_numpy()
            G = [t.to_numpy(float)[i] for t in F[u]]; mk = (s * x.mkt).to_numpy(); G[0] = np.hstack([G[0], np.c_[d["base" + u].to_numpy()[i] - mk, mk]])
            f = keep["beat" + u].predict(G); test = x[x.tip >= W.START]
            fairs = {f"beat {k}": x.mkt + s * f[k] for k in KINDS}
            for c in ["base" + u] + [f"{g}_{k}{u}" for g in ("result", "close") for k in ("all", "cross", "trees")]:
                x["v"] = s * d[c].to_numpy()[i]; fairs[c.removesuffix("_t")] = W.walk(x, ["v"])[0]
            for n, v in fairs.items(): rows.append(W.line(f"{kind[10:]} {n}", h, W.bets(test, v[test.index]).assign(moved=np.nan), len(test)))
    r = pd.DataFrame(rows).drop(columns="moved"); r["ok"] = (r.cents >= 2) & (r.t >= 2) & (r.bets >= 100) & (r.half1 > 0) & (r.half2 > 0)
    live = r.test.str.endswith("base"); b = r[~live]
    print(f"Polymarket US: {b.ok.sum()} of {len(b)} pass; all bets together {(b.cents.fillna(0) * b.bets).sum() / max(b.bets.sum(), 1):+.1f}c, live model {(r[live].cents.fillna(0) * r[live].bets).sum() / max(r[live].bets.sum(), 1):+.1f}c")
    print(r[r.bets >= 30].sort_values("t", ascending=False).head(8).to_string(index=False))


def nfl():
    import nfl_bigplay as B, book_weights as W, nfl_thin as T
    N, C = B.N, W.C
    g = B.games(); ids = pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id"]).dropna().drop_duplicates("pfr_id")
    g["home_out"], g["away_out"] = N.missing(g, pd.read_csv("data/nfl/injuries.csv.gz"), pd.read_csv("data/nfl/snaps.csv.gz"), ids); g["home_lock"], g["away_lock"] = N.locked(g)
    out, lock = g.home_out - g.away_out, g.home_lock - g.away_lock
    fc = pd.read_csv(N.FORECASTS).set_index("game_id"); g["rain"] = (g.game_id.map(fc.precip) >= 1) * 1.0
    d = pd.DataFrame(dict(game_id=g.game_id, season=g.season, day=(g.gameday - pd.Timestamp("1999-01-01")).dt.days, base=g.margin + N.OUT_PTS * out + N.LOCKED * lock,
                          base_t=g.points + N.RAIN * g.rain, close=g.spread_line, close_t=g.total_line, res=g.result, res_t=g.total))
    t = pd.read_csv("data/nfl/team_games.csv.gz").drop(columns=["season", "week"])
    for f, k in (("team_extra", "posteam"), ("team_yards", "team"), ("team_bigplay", "posteam")):
        e = pd.read_csv(f"data/nfl/{f}.csv.gz").rename(columns={k: "posteam"}).drop(columns=["season", "week"], errors="ignore"); t = t.merge(e, "left", ["game_id", "posteam"], suffixes=("", "_" + f))
    t["posteam"] = t.posteam.replace(N.MOVED); L = pd.concat([g[["game_id", s + "_team", s + "_score"]].set_axis(["game_id", "posteam", "pts"], axis=1) for s in ("home", "away")])
    t = t.merge(L, on=["game_id", "posteam"]); q = lambda a, b: t[a] / t[b].where(t[b] > 0)
    S = pd.DataFrame({"points": t.pts, "plays": t.plays, "EPA": q("epa", "plays"), "success": q("success", "plays"), "pass yards": t.passing_yards, "yards per pass": q("passing_yards", "attempts"), "pass EPA": q("passing_epa", "dropbacks"),
        "rush yards": t.rushing_yards, "yards per rush": q("rushing_yards", "carries"), "rush EPA": q("rushing_epa", "carries"), "sacks": q("sacks", "dropbacks"), "interceptions": t.interceptions, "fumbles": t.fumbles_lost,
        "penalties": t.penalties, "no huddle": q("no_huddle", "plays"), "possession": t.possession_s, "early-down EPA": q("ed_epa", "ed_n"), "late-down EPA": q("ld_epa", "ld_n"), "close-game EPA": q("ng_epa", "ng_n"),
        "special teams": t.st_epa, "3rd down": q("c3", "a3"), "red-zone trips": t.rz, "red-zone TDs": q("rztd", "rz"), "pass rate over expected": q("poe", "poe_n"), "4th-down tries": t.go4,
        "25+ yard plays": q("big", "plays"), "air yards": q("air", "att"), "completions": q("comp", "att"), "completions over expected": q("cpoe", "cpoe_n"), "yards after catch": q("yac", "comp"), "yards after contact": q("after", "carries_team_bigplay" if "carries_team_bigplay" in t else "carries")})
    S = (S - S.mean()) / S.std(); S.index = pd.MultiIndex.from_frame(t[["game_id", "posteam"]]); assert S.index.is_unique
    y = np.stack([S.reindex(pd.MultiIndex.from_arrays([g.game_id, g[s + "_team"]])).to_numpy(float) for s in ("home", "away")], axis=1)
    week = d.day.groupby([g.season, g.week]).transform("min").to_numpy(); r = lambda hl, lam: rate(g.home_team, g.away_team, g.location != "Home", week, y, hl, lam)[0]
    long, hot = r(200, 4), r(28, 3); F = {}
    for u, sg in (("", -1), ("_t", 1)):
        lin, clash, cross = columns(long, hot, list(S.columns), sg)
        ctx = dict(base=d["base" + u], other=d["base_t" if not u else "base"].abs(), qb=g.home_qbx + sg * g.away_qbx, out=g.home_out + sg * g.away_out, rest=g.home_rest.clip(4, 14) + sg * g.away_rest.clip(4, 14), division=g.div_game,
            neutral=(g.location != "Home") * 1, week=g.week, indoor=g.indoor, wind=g.mph, wind15=(g.mph >= 15) * 1, cold=(40 - g.temp).clip(lower=0).fillna(0), rain=g.rain, turf=(g.surface.fillna("grass").str.strip() != "grass") * 1, night=(g.gametime.fillna("13:00") >= "19:00") * 1)
        gap = pd.concat([pd.DataFrame({"i": g.index, "team": g[s + "_team"], "v": k * (g.total - g.total_line if u else g.result - g.spread_line), "l": k * (d["close" + u] - d["base" + u])}) for s, k in (("home", 1), ("away", sg))])
        gap = gap.sort_values("i", kind="stable")
        for n in (3, 8):
            for c in "vl":
                gap["m"] = gap.groupby("team")[c].transform(lambda v: v.shift().rolling(n, min_periods=1).mean()).fillna(0); w = np.r_[[1] * len(g), [sg] * len(g)]
                m = pd.concat([gap[gap.team.to_numpy() == g[s + "_team"].reindex(gap.i).to_numpy()].set_index("i").m * k for s, k in (("home", 1), ("away", sg))]).groupby(level=0).sum()
                ctx[f"{'result' if c == 'v' else 'line'} surprise, last {n}"] = m.reindex(g.index)
        F[u] = (pd.concat([lin, pd.DataFrame(ctx).fillna(0).reset_index(drop=True)], axis=1), clash, cross)
    print(f"NFL: {len(g)} games, {F[''][0].shape[1]} variables, {F[''][1].shape[1] + F[''][2].shape[1]} matchups")
    d, keep = run(d, F, range(2015, 2027), [range(2015, 2020), range(2020, 2023), range(2023, 2027)], 2004)
    z = d[d.season >= 2020]
    for u in ("", "_t"): print("2020+ only", u or "spread", {c: round((z["res" + u] - z[c + u]).abs().mean(), 3) for c in ["base", "close"] + [f"{g}_{k}" for g in ("result", "close") for k in ("linear", "cross", "trees", "all")]})
    p = T.load(); p = p[p.type.isin(["team_full_game_spread", "team_full_game_total", "game_full_game_total"]) & p.game_id.isin(d.game_id)]; i = pd.Series(d.index, d.game_id)
    p = p.assign(type=p.type.str.replace("^(team|game)_", "", regex=True), event=p.game_id, side=0, row=p.game_id.map(i), sign=-1, tip=p.game_id.map(g.set_index("game_id").gameday.dt.strftime("%Y-%m-%d")))
    C.SD, W.START = {"full_game_spread": T.SD_M, "full_game_total": T.SD_T}, "2026-10-05"
    def x_at(h):
        x = C.main_lines(p, h); x["res"] = np.where(x.type == "full_game_spread", -d.res.to_numpy()[x.row], d.res_t.to_numpy()[x.row]); return x
    us(x_at, (24, 6, 1), d, F, keep, W, C)
    return d


def cbb():
    import cbb_ablate as A, book_weights as W, pm_cbb
    C, V, R = W.C, A.V, A.R
    A.FITS = {"full": {}}; fits = A.all_ratings()[0]["full"].set_index("event_id"); d = A.base_table(); d[["own", "own_t", "mkt", "mkt_t"]] = fits.reindex(d.event_id).to_numpy()
    ch = A.CH[A.V.LUCK0, True]; box = A.TAB["team_box"].drop_duplicates(["game_id", "team_id"]).copy(); q = lambda a, b: a / b.where(b > 0)
    opp = box.merge(box[["game_id", "team_id", "dreb"]].set_axis(["game_id", "opponent_team_id", "odreb"], axis=1), "left", ["game_id", "opponent_team_id"]).odreb.to_numpy()
    poss = box.fga - box.oreb + box.tov + .44 * box.fta
    S = pd.DataFrame({"pace": poss, "points per trip": q(box.team_score, poss), "shooting": q(box.fgm + .5 * box.fg3m, box.fga), "2pt %": q(box.fgm - box.fg3m, box.fga - box.fg3a), "3pt %": q(box.fg3m, box.fg3a), "3pt tries": q(box.fg3a, box.fga),
        "free throws": q(box.fta, box.fga), "FT %": q(box.ftm, box.fta), "off rebounds": q(box.oreb, box.oreb + opp), "turnovers": q(box.tov, poss), "assists": q(box.ast, box.fgm), "steals": q(box.stl, poss), "blocks": q(box.blk, box.fga), "fouls": q(box.pf, poss)})
    S = S.replace([np.inf, -np.inf], np.nan); S = (S - S.mean()) / S.std(); S = S.clip(-5, 5); S.index = pd.MultiIndex.from_frame(box[["game_id", "team_id"]])
    names, end, eh, G = list(S.columns), {}, {}, {}
    for s in range(2010, 2028):
        g = ch[s][0]; y = np.stack([S.reindex(pd.MultiIndex.from_arrays([g.event_id, g[k + "_id"]])).to_numpy(float) for k in ("home", "away")], axis=1)
        day = (g.day - g.day.min()).dt.days.to_numpy(); pr = {t: .6 * v for t, v in end.items()}
        G[s] = (g.home_id, g.away_id, g.neutral, day, y), pr; end = rate(*G[s][0], 150, 5, pr, end_only=True)[1]
    pts_in = {s: (ch[s][0], {t: (V.CARRY * o, V.CARRY * e) for t, (o, e) in ch[s - 1][2].items()}) for s in range(2010, 2024)}
    with ProcessPoolExecutor(4) as ex:
        L, H = ([ex.submit(rate, *G[s][0], hl, 5, G[s][1]) for s in G] for hl in (150, 15)); pts = [ex.submit(A.daily, g, g, {g.day.min(): e}, 5.0, 150.0, 3.0) for g, e in pts_in.values()]
        G = {s: (ch[s][0], l.result()[0], h.result()[0]) for s, l, h in zip(G, L, H)}; pts = pd.concat([x.result() for x in pts], ignore_index=True)
    # weights of the box stats learned on 2010-23 results go in as one more variable
    old = pd.concat([G[s][0].assign(season=s, k=np.arange(len(G[s][0]))) for s in range(2010, 2024)], ignore_index=True); L, H = (np.concatenate([G[s][j] for s in range(2010, 2024)]) for j in (1, 2))
    real = A.TAB["games"].drop_duplicates("game_id").set_index("game_id"); hs, as_ = old.event_id.map(real.home_score), old.event_id.map(real.away_score)
    n0 = [G[s][0].event_id.to_numpy() for s in A.SEASONS]; ix = pd.Series(np.arange(sum(map(len, n0))), np.concatenate(n0)).reindex(d.event_id).to_numpy(); assert not np.isnan(ix).any(); ix = ix.astype(int)
    long, hot = (np.concatenate([G[s][j] for s in A.SEASONS])[ix] for j in (1, 2))
    # live model as it would have run
    d["base"] = V.M_W[0] * d.own + V.M_W[1] * d.mkt; d["base_t"] = np.nan
    for s in A.SEASONS:
        g, k = ch[s][0], d.season == s; first = next(iter(A.priors(A.CH[A.V.LUCK0, True], s, tuple(A.ROSTER), A.W[A.V.LUCK0, True, tuple(A.ROSTER)]).values()))
        z = d[k][["event_id", "day", "home_id", "away_id"]].assign(own=d.own_t[k], mkt=d.mkt_t[k], close=d.close_t[k]).join(V.total_inputs(g, s, A.TAB, first).set_index(g.event_id), on="event_id"); d.loc[k, "base_t"] = V.totals(z)
    av = pd.concat([pd.read_csv(f"data/cbb/avail_{s}.csv.gz") for s in A.SEASONS]).drop_duplicates(["event_id", "team_id"]).set_index(["event_id", "team_id"]).avail_prev
    lt = pd.concat([pd.DataFrame({"i": d.index, "s": d.season, "day": d.day, "t": d[k + "_id"]}) for k in ("home", "away")]).sort_values("day", kind="stable")
    lt["rest"] = lt.groupby(["s", "t"]).day.diff().dt.days.fillna(7).clip(1, 7); lt["no"] = lt.groupby(["s", "t"]).cumcount(); lt["w"] = 0.0
    side = {k: lt.merge(d[[k + "_id"]].rename(columns={k + "_id": "t"}).assign(i=d.index), on=["i", "t"]).set_index("i").sort_index() for k in ("home", "away")}
    conf = d.event_id.map(real.conference_competition).astype(str).eq("True") * 1.0; d["avail"] = 0.0; F = {}
    for u, sg in (("", -1), ("_t", 1)):
        lin, clash, cross = columns(long, hot, names, sg); a, b, _ = columns(L, H, names, sg); y = ((hs + as_ if u else hs - as_) - pts["t" if u else "m"]).to_numpy(); k = np.isfinite(y)
        f = Ridge(np.hstack([a, b])[k], y[k]); print("box weights 2010-23,", "total" if u else "spread", f"(strength {f.alpha}):", ", ".join(f"{n} {w:+.2f}" for n, w in pd.Series(f.w, [*a, *b]).sort_values(key=abs, ascending=False).head(6).items()))
        get = lambda k: av.reindex(pd.MultiIndex.from_arrays([d.event_id, d[k + "_id"]])).fillna(0).to_numpy()
        ctx = dict(base=d["base" + u], other=d["base_t" if not u else "base"].abs(), results=d["own" + u], lines=d["mkt" + u], old_formula=f.predict(np.hstack([lin, clash])), missing=get("home") + sg * get("away"), neutral=d.neutral * 1.0, conference=conf,
            season_day=(d.day - d.groupby("season").day.transform("min")).dt.days, rest=side["home"].rest + sg * side["away"].rest, games=np.minimum(side["home"].no, side["away"].no))
        for n in (3, 8):
            for name, v in (("result", d["res" + u] - d["close" + u]), ("line", d["close" + u] - d["base" + u])): ctx[f"{name} surprise, last {n}"] = pd.concat([V.form(d[d.season == s], v[d.season == s], n, sg) for s in A.SEASONS])
        F[u] = (pd.concat([lin, pd.DataFrame(ctx).fillna(0)], axis=1), clash, cross)
    print(f"CBB: {len(d)} games, {F[''][0].shape[1]} variables, {F[''][1].shape[1] + F[''][2].shape[1]} matchups")
    d, keep = run(d, F, (2025, 2026, 2027), [[2025], [2026], [2027]], 2024)
    now = d[d.season == 2027]; f = tempfile.mktemp(".csv"); now.assign(pred_margin=now.base, pred_total=now.base_t, home_score=(now.res_t + now.res) / 2, away_score=(now.res_t - now.res) / 2).to_csv(f, index=False)
    p = C.load(f); os.remove(f); p = p[p.type.isin(W.KINDS)]; g = pd.read_csv("data/cbb/espn_games_2027.csv.gz", dtype={"event_id": str})
    ev = p.drop_duplicates("event")[["event", "tip", "team1", "team2"]].rename(columns={"team1": "team", "team2": "other"}); ev = pm_cbb.match(ev, g.assign(home_name=g.home, away_name=g.away)).dropna(subset=["event_id"]).set_index("event")
    p["row"], p["sign"] = p.event.map(ev.event_id).map(pd.Series(now.index, now.event_id.astype(str))), np.where(p.event.map(ev.team_is_home).astype(bool), 1, -1); p = p.dropna(subset=["row"]).astype({"row": int})
    us(lambda h: C.main_lines(p, h).assign(res=lambda x: np.where(x.type == "full_game_spread", x.m, x.t)), (24, 12, 6, 1), d, F, keep, W, C)
    return d


if __name__ == "__main__":
    # ratings must not see the day they predict: change the last day's stats and nothing before or on that day may move
    rng = np.random.default_rng(0); h, a, y = np.arange(40) % 5, np.arange(40) % 5 + 5, rng.normal(size=(40, 2, 2)); y2 = y.copy(); y2[35:] += 9
    assert np.allclose(*(rate(h, a, [False] * 40, np.arange(40) // 5, v, 30, 1)[0] for v in (y, y2)))
    d = {"nfl": nfl, "cbb": cbb}[sys.argv[1]]()
    if len(sys.argv) > 2: d.to_pickle(sys.argv[2])
