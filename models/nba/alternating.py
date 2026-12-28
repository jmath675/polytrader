"""NBA spreads, totals and player props, 2000 to now. Fitted on even seasons (2000, 2002, ... 2026), tested on odd ones (season = the year it ends).
features() walks every game in order, so a game's inputs only use games before it, plus who suited up (known about 30 minutes before tip-off)."""
import glob, os, re, unicodedata
from collections import defaultdict
import numpy as np, pandas as pd

D = "data/nba"
STAT = ["minutes", "points", "reb", "assists", "three_point_field_goals_made", "field_goals_attempted", "free_throws_attempted",
        "three_point_field_goals_attempted", "turnovers", "steals", "blocks", "value"]
SHORT = ["min", "pts", "reb", "ast", "fg3", "fga", "fta", "fg3a", "tov", "stl", "blk", "val"]
PROPS = {"pts": 1, "reb": 2, "ast": 3, "fg3": 4}


def load(since=None):
    G = pd.concat([pd.read_csv(f) for f in (f"{D}/games_early.csv.gz", f"{D}/games.csv.gz") if os.path.exists(f)])
    if since: G = G[G.season >= since]
    G = G[(G.status == "STATUS_FINAL") & G.season_type.isin([2, 3, 5]) & (G.home_id <= 30) & (G.away_id <= 30)].drop_duplicates("game_id")
    G["tip"] = pd.to_datetime(G.tip, utc=True, format="mixed")
    G["date"] = G.tip.dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize()
    B = pd.concat([pd.read_csv(f, low_memory=False) for f in sorted(glob.glob(f"{D}/box_*.csv.gz")) if int(f[-11:-7]) >= (since or 0)])
    B = B[B.game_id.isin(G.game_id) & B.athlete_id.notna()].drop_duplicates(["game_id", "athlete_id"]).copy()
    num = ["minutes", "points", "offensive_rebounds", "defensive_rebounds", "assists", "steals", "blocks", "turnovers", "fouls"] + \
          [f"{k}_{x}" for k in ("field_goals", "three_point_field_goals", "free_throws") for x in ("made", "attempted")]
    B[num] = B[num].apply(pd.to_numeric, errors="coerce").fillna(0)
    B["reb"] = B.offensive_rebounds + B.defensive_rebounds
    B["value"] = (B.points + .4 * B.field_goals_made - .7 * B.field_goals_attempted - .4 * (B.free_throws_attempted - B.free_throws_made) + .7 * B.offensive_rebounds
                  + .3 * B.defensive_rebounds + B.steals + .7 * B.assists + .7 * B.blocks - .4 * B.fouls - B.turnovers)
    B["starter"] = B.starter.astype(str).str.lower().eq("true")
    return G.sort_values(["tip", "game_id"]).reset_index(drop=True), B


def features(G, B, rate=.04, carry=.85, fast=.2, slow=.03, pace_rate=.08):
    """(games, players): one row per game, one row per player who played, with inputs known before tip-off."""
    B = B[B.minutes > 0]
    box = {k: v for k, v in B.groupby("game_id")}
    T = defaultdict(lambda: dict(off=0., deff=0., pace=0., allow=np.zeros(4), last=None, n=0, season=None, dates=[], roster={}, form=0.))
    P, lg, gs, ps = {}, dict(eff=1.04, pace=92., allow=np.array([97., 42., 22., 6.])), [], []
    for g in G.itertuples():
        b = box.get(g.game_id)
        if b is None or b.team_id.nunique() < 2: continue
        side, row = {}, dict(game_id=g.game_id, season=g.season, date=g.date, playoffs=int(g.season_type == 3), neutral=int(g.neutral == True),
                             home_id=g.home_id, away_id=g.away_id, hs=g.home_score, as_=g.away_score, lg_eff=lg["eff"], lg_pace=lg["pace"])
        for w, tid in (("h", g.home_id), ("a", g.away_id)):
            t = T[tid]
            if t["season"] != g.season:
                if t["season"]:
                    for k in ("off", "deff", "pace", "form"): t[k] *= carry
                t.update(season=g.season, n=0, dates=[], roster={})
            x = b[b.team_id == tid]; ids = x.athlete_id.to_numpy(); on = set(ids)
            # rotation players on this team in its last 10 games who are not playing today
            miss = [P[i] for i, n in t["roster"].items() if i not in on and t["n"] - n < 10 and P[i]["team"] == tid and P[i]["s"][0] > 12]
            play = [P[i] for i in ids if i in P and P[i]["s"][0] > 12]   # rotation only: deep bench playing gives away a blowout
            side[w] = dict(t=t, x=x, miss_min=sum(p["s"][0] for p in miss), miss_fga=sum(p["s"][5] for p in miss), miss_ast=sum(p["s"][3] for p in miss), miss_reb=sum(p["s"][2] for p in miss))
            d = [(g.date - q).days for q in t["dates"][-7:]]
            row |= {f"{w}_off": t["off"], f"{w}_def": t["deff"], f"{w}_pace": t["pace"], f"{w}_form": t["form"], f"{w}_n": t["n"], f"{w}_rest": min(d[-1], 5) if d else 5,
                    f"{w}_last7": sum(q <= 7 for q in d), f"{w}_lineup": 240 * sum(p["s"][11] for p in play) / max(sum(p["s"][0] for p in play), 100),
                    f"{w}_miss_val": sum(p["s"][11] - .25 * p["s"][0] for p in miss), f"{w}_miss_min": side[w]["miss_min"],
                    f"{w}_start_val": sum(P[i]["s"][11] for i in x.athlete_id[x.starter] if i in P)}
        gs.append(row)
        # per player
        for w, o in (("h", "a"), ("a", "h")):
            x, t, u = side[w]["x"], side[w]["t"], side[o]["t"]
            v = x[STAT].to_numpy(float)
            for i, name, st, y in zip(x.athlete_id, x.athlete_display_name, x.starter, v):
                p = P.get(i)
                if p and p["n"] >= 5:
                    r = dict(game_id=g.game_id, season=g.season, athlete_id=i, name=name, home=int(w == "h"), starter=int(st), start_rate=p["st"], n=p["n"], sn=p["sn"] if p["season"] == g.season else 0,
                             gap=min((g.date - p["date"]).days, 30), same_team=int(p["team"] == t["id"]) if "id" in t else 1, rest=row[f"{w}_rest"], playoffs=row["playoffs"],
                             opp_def=u["deff"], pace=t["pace"] + u["pace"], lg_eff=lg["eff"], lg_pace=lg["pace"], **{k: side[w][k] for k in ("miss_min", "miss_fga", "miss_ast", "miss_reb")},
                             margin_guess=100 * (t["off"] - t["deff"] - u["off"] + u["deff"]))
                    r |= {f"f_{k}": q for k, q in zip(SHORT, p["f"])} | {f"s_{k}": q for k, q in zip(SHORT, p["s"])}
                    r |= {f"avg_{k}": (p["tot"][j] / p["sn"] if p["season"] == g.season and p["sn"] else p["s"][j]) for k, j in PROPS.items()}
                    r |= {f"sd_{k}": np.sqrt(max(p["sq"][j] - p["s"][j] ** 2, 0)) for k, j in PROPS.items()}
                    r |= {f"opp_{k}": u["allow"][j] for j, k in enumerate(PROPS)} | {f"y_{k}": y[j] for k, j in PROPS.items()} | {"y_min": y[0]}
                    ps.append(r)
        if getattr(g, "future", False) is True:   # not played yet (paper.py): inputs only, but later games must see it on the calendar
            for w in "ha": side[w]["t"]["dates"].append(g.date)
            continue
        # update after the game
        S = {w: side[w]["x"][["field_goals_attempted", "free_throws_attempted", "offensive_rebounds", "turnovers", "minutes", "reb", "assists", "three_point_field_goals_made"]].sum() for w in "ha"}
        poss = np.mean([q.field_goals_attempted + .44 * q.free_throws_attempted - q.offensive_rebounds + q.turnovers for q in S.values()])
        mins = max(S["h"].minutes, S["a"].minutes, 235) / 5
        if poss > 60:
            pace, h, a = poss * 48 / max(mins, 48), T[g.home_id], T[g.away_id]
            adv = 0 if row["neutral"] else .012
            eh, ea = g.home_score / poss - lg["eff"] - adv, g.away_score / poss - lg["eff"] + adv
            r = max(rate, 1 / (min(h["n"], a["n"]) + 12))
            dh, da, dp = eh - h["off"] - a["deff"], ea - a["off"] - h["deff"], pace - lg["pace"] - h["pace"] - a["pace"]
            h["off"] += r * dh; a["deff"] += r * dh; a["off"] += r * da; h["deff"] += r * da; rp = max(pace_rate, 1 / (min(h["n"], a["n"]) + 12)); h["pace"] += rp * dp; a["pace"] += rp * dp
            m = 100 * (dh - da); h["form"] += .15 * (m - h["form"]); a["form"] += .15 * (-m - a["form"])
            lg["eff"] += .003 * ((g.home_score + g.away_score) / 2 / poss - lg["eff"]); lg["pace"] += .003 * (pace - lg["pace"])
            for w, o, sc in (("h", "a", g.home_score), ("a", "h", g.away_score)):
                y = np.array([sc, S[w].reb, S[w].assists, S[w].three_point_field_goals_made]) * 48 / max(mins, 48)
                lg["allow"] += .002 * (y - lg["allow"]); u = side[o]["t"]; u["allow"] = u["allow"] + .06 * (y / lg["allow"] - 1 - u["allow"])
        for w, tid in (("h", g.home_id), ("a", g.away_id)):
            t = side[w]["t"]; t["id"] = tid; t["n"] += 1; t["dates"].append(g.date); x = side[w]["x"]
            for i, st, y in zip(x.athlete_id, x.starter, x[STAT].to_numpy(float)):
                p = P.get(i)
                if p is None: p = P[i] = dict(f=y.copy(), s=y * .7, sq=y ** 2, n=0, sn=0, season=g.season, tot=np.zeros(len(STAT)), st=float(st))
                if p["season"] != g.season: p.update(season=g.season, sn=0, tot=np.zeros(len(STAT)))
                k = max(slow, 1 / (p["n"] + 2))
                p["f"] = p["f"] + max(fast, 1 / (p["n"] + 2)) * (y - p["f"]); p["s"] = p["s"] + k * (y - p["s"]); p["sq"] = p["sq"] + k * (y ** 2 - p["sq"])
                p["st"] += .25 * (st - p["st"]); p["n"] += 1; p["sn"] += 1; p["tot"] = p["tot"] + y; p["date"], p["team"] = g.date, tid
                t["roster"][i] = t["n"]
    return pd.DataFrame(gs), pd.DataFrame(ps)


# ---- game models: ridge on team ratings, form, rest and who is missing ----
MARGIN = ["net", "d_form", "d_lineup", "d_miss_val", "d_miss_min", "d_start_val", "h_b2b", "a_b2b", "d_rest", "d_last7", "neutral", "playoffs"]
TOTAL = ["pts", "poss", "s_off", "s_def", "s_lineup", "s_miss_val", "s_miss_min", "s_start_val", "h_b2b", "a_b2b", "s_last7", "neutral", "playoffs", "season"]


def game_inputs(g):
    g = g.copy()
    for k in ("off", "def", "pace", "form", "rest", "last7", "lineup", "miss_val", "miss_min", "start_val"):
        g["d_" + k], g["s_" + k] = g["h_" + k] - g["a_" + k], g["h_" + k] + g["a_" + k]
    g["h_b2b"], g["a_b2b"] = (g.h_rest == 1) * 1, (g.a_rest == 1) * 1
    g["poss"] = g.lg_pace + g.s_pace; g["net"] = (g.d_off - g.d_def) * g.poss; g["pts"] = g.poss * (2 * g.lg_eff + g.s_off + g.s_def)
    g["margin"], g["total"] = g.hs - g.as_, g.hs + g.as_
    return g


def fit_game(tr, cols, y):
    from sklearn.linear_model import RidgeCV
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), RidgeCV(np.logspace(0, 4, 9))).fit(tr[cols], tr[y])


# ---- player props: boosted trees for the average, then a negative binomial for the chance of N or more ----
BASE = ["starter", "start_rate", "st_chg", "n", "sn", "gap", "same_team", "rest", "home", "playoffs", "miss_min", "miss_fga", "miss_ast", "miss_reb",
        "margin_guess", "opp_def", "pace", "pace_t", "lg_eff", "f_min", "s_min", "s_fga", "f_fga", "s_fta", "s_fg3a", "f_fg3a", "s_ast", "s_reb", "s_pts", "s_val", "s_blk"]


def prop_cols(k): return list(dict.fromkeys(BASE + [f"f_{k}", f"s_{k}", f"avg_{k}", f"sd_{k}", f"opp_{k}", f"r_{k}", f"rf_{k}"]))


def prop_inputs(p):
    p = p[p.s_min >= 12].copy()   # players averaging 12+ minutes
    for k in PROPS: p["r_" + k], p["rf_" + k] = p["s_" + k] / p.s_min, p["f_" + k] / p.f_min.clip(lower=4)
    p["st_chg"], p["pace_t"] = p.starter - p.start_rate, p.pace + p.lg_pace
    return p


def fit_prop(tr, k):
    """(mean model, variance weights). The variance is fitted on seasons the mean model hasn't seen."""
    import lightgbm as lgb
    new = lambda: lgb.LGBMRegressor(objective="poisson", n_estimators=350, learning_rate=.04, num_leaves=31, min_child_samples=200, subsample=.7, subsample_freq=1,
                                    colsample_bytree=.6, reg_lambda=10, random_state=0, verbose=-1)
    late = tr.season.isin(sorted(tr.season.unique())[-3:]); a, b = tr[~late], tr[late]
    q = new().fit(a[prop_cols(k)], a["y_" + k]).predict(b[prop_cols(k)])
    X = np.c_[q, q ** 2, b["sd_" + k] ** 2]
    return new().fit(tr[prop_cols(k)], tr["y_" + k]), np.linalg.lstsq(X / q[:, None], (b["y_" + k] - q) ** 2 / q, rcond=None)[0]


def prob_at_least(line, q, sd, w):
    from scipy.stats import nbinom
    phi = np.maximum(np.c_[q, q ** 2, sd ** 2] @ w / q, 1.02)
    return nbinom.sf(np.asarray(line) - 1, q / (phi - 1), 1 / phi)


# ---- the test: odd seasons only. Rules written before any odd season was scored. ----
def plain(s):
    s = re.sub(r"[^a-z ]", "", unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower())
    return re.sub(r" (jr|sr|ii|iii|iv)$", "", s.strip())


def market_props(p):
    """This season's Polymarket US player props joined to p (one row per player-game), prices 15 minutes before tip-off."""
    M = pd.concat([pd.read_csv(f) for f in glob.glob(f"{D}/us_prices/*.csv.gz")])
    kind = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3"}
    M = M[M.type.isin(kind)].drop_duplicates("slug")
    M["stat"], M["who"], M["date"] = M.type.map(kind), M.title.str.replace(r"\s+\d+\+.*", "", regex=True).map(plain), pd.to_datetime(M.event.str[-10:])
    p = p.assign(who=p.name.map(plain))
    return M.merge(p, on=["date", "who"]).dropna(subset=["l_0.25", "s_0.25"])


PHASES = ["early (games 1-27)", "mid (28-55)", "late (56+)", "playoffs"]


def phase(g):
    n = g[["h_n", "a_n"]].min(axis=1)
    return np.where(g.playoffs == 1, PHASES[3], np.where(n < 27, PHASES[0], np.where(n < 55, PHASES[1], PHASES[2])))


def hit(side, result, k):
    k = k & (result != 0) & result.notna(); n = int(k.sum())
    return f"{(np.sign(side[k]) == np.sign(result[k])).mean():.1%} of {n}" if n else "none"


def score(g, p):
    L = pd.read_csv(f"{D}/lines_all.csv.gz").drop(columns=["season", "source"])
    g = game_inputs(g).merge(L, on="game_id", how="left"); tr, te = g[g.season % 2 == 0], g[g.season % 2 == 1].copy()
    te["pm"], te["pt"] = fit_game(tr, MARGIN, "margin").predict(te[MARGIN]), fit_game(tr, TOTAL, "total").predict(te[TOTAL])
    print(f"winner {((te.pm > 0) == (te.margin > 0)).mean():.1%} of {len(te)}; 65%+ favorites {((te.pm > 0) == (te.margin > 0))[te.pm.abs() >= 5].mean():.1%} of {(te.pm.abs() >= 5).sum()}")
    ok = te.close_spread.notna()
    print(f"miss: spread {(te.pm - te.margin)[ok].abs().mean():.2f} (closing line {(te.margin + te.close_spread)[ok].abs().mean():.2f}), "
          f"total {(te.pt - te.total)[ok].abs().mean():.2f} (closing line {(te.total - te.close_total)[ok].abs().mean():.2f})")
    for name, pred, y, close, open_ in (("spread", te.pm, te.margin, -te.close_spread, -te.open_spread), ("total", te.pt, te.total, te.close_total, te.open_total)):
        for when, line in (("close", close), ("open", open_)):
            print(f"{name} vs {when}: " + ", ".join(f"{e}+ off {hit(pred - line, y - line, (pred - line).abs() >= e)}" for e in (0, 3, 5, 7)))
    te["phase"] = phase(te)
    for ph in PHASES:
        x = te[te.phase == ph]; ok = x.close_spread.notna() & x.close_total.notna(); fav = ok & (x.close_spread != 0); w = (x.pm > 0) == (x.margin > 0)
        es, et, eo = x.pm + x.close_spread, x.pt - x.close_total, x.pt - x.open_total; rs, rt, ro = x.margin + x.close_spread, x.total - x.close_total, x.total - x.open_total
        print(f"{ph}: winner {w.mean():.1%} of {len(x)} (same games with a line: model {w[fav].mean():.1%}, Vegas favorite {((x.close_spread < 0) == (x.margin > 0))[fav].mean():.1%})\n"
              f"  miss spread {(x.pm - x.margin)[ok].abs().mean():.2f} vs line {rs[ok].abs().mean():.2f}, total {(x.pt - x.total)[ok].abs().mean():.2f} vs line {rt[ok].abs().mean():.2f}\n"
              f"  spread vs close {hit(es, rs, es.abs() >= 0)}, 3+ off {hit(es, rs, es.abs() >= 3)}; total vs close {hit(et, rt, et.abs() >= 0)}, 5+ off {hit(et, rt, et.abs() >= 5)}; total vs open 5+ off {hit(eo, ro, eo.abs() >= 5)}")
    p = prop_inputs(p.merge(te[["game_id", "phase"]], on="game_id", how="left").merge(g[["game_id", "date"]], on="game_id")); tr, te = p[p.season % 2 == 0], p[p.season % 2 == 1].copy()
    W = {}
    for k in PROPS:
        m, W[k] = fit_prop(tr, k); te["q_" + k] = m.predict(te[prop_cols(k)])
        line = np.floor(te["avg_" + k]) + .5; e = te["q_" + k] - line; top = (e.abs() / np.sqrt(line + 1)).rank(pct=True) >= .8
        print(f"{k}: miss {(te['q_' + k] - te['y_' + k]).abs().mean():.2f} (season average {(te['avg_' + k] - te['y_' + k]).abs().mean():.2f}); "
              f"over/under the season average {hit(e, te['y_' + k] - line, e.abs() >= 0)}, strongest fifth {hit(e, te['y_' + k] - line, top)}")
        print("  strongest fifth by phase: " + ", ".join(f"{ph.split()[0]} {hit(e, te['y_' + k] - line, top & (te.phase == ph))}" for ph in PHASES))
    M = market_props(te[te.season == te.season.max()])
    M["prob"] = np.nan
    for k in PROPS:
        r = M.stat == k; M.loc[r, "prob"] = prob_at_least(M.line[r], M.loc[r, "q_" + k].to_numpy(), M.loc[r, "sd_" + k].to_numpy(), W[k])
    M["won"] = [float(M.at[i, "y_" + s] >= l) for i, s, l in zip(M.index, M.stat, M.line)]
    M["mid"] = (M["l_0.25"] + 100 - M["s_0.25"]) / 200
    # one line per player and stat: the one nearest 50/50
    C = M.loc[(M.mid - .5).abs().groupby([M.game_id, M.athlete_id, M.stat]).idxmin()]; C = C[C.mid.between(.4, .6)]
    print(f"props vs Polymarket, lines nearest 50/50: model {((C.prob > C.mid) == (C.won == 1)).mean():.1%} of {len(C)}, market favorite {((C.mid > .5) == (C.won == 1)).mean():.1%}; "
          f"error (Brier) model {((M.prob - M.won) ** 2).mean():.4f}, market {((M.mid - M.won) ** 2).mean():.4f} on {len(M)} lines")
    S = pd.concat([M.assign(ask=M["l_0.25"] / 100, pr=M.prob, win=M.won), M.assign(ask=M["s_0.25"] / 100, pr=1 - M.prob, win=1 - M.won)])
    S["edge"] = S.pr - S.ask - .0695 * S.ask * (1 - S.ask); S = S[S.ask.between(.2, .8)]
    S = S.sort_values("edge").drop_duplicates(["game_id", "athlete_id", "stat"], keep="last")
    for e in (.03, .05, .10):
        b = S[S.edge >= e]; pnl = b.win - b.ask - .0695 * b.ask * (1 - b.ask)
        print(f"  bets with {e:.0%}+ edge after fees: won {b.win.mean():.1%} of {len(b)} at an average price of {b.ask.mean():.1%}, profit {pnl.sum() / b.ask.sum():+.1%} per dollar")
    return te, M



# ---- props against sportsbooks (2023-24 on). Written before any sportsbook prop was scored. Test: 2024-25 and 2026-27. ----
def decimal(o): return np.where(o > 0, 1 + o / 100, 1 - 100 / np.minimum(o, -1))


def logit(q): q = np.clip(q, .01, .99); return np.log(q / (1 - q))


def book_lines(b):
    """Raw sportsbook prop rows -> one row per bettable book and line with decimal odds, plus `fair`, the books' average no-vig chance of the over."""
    b = b.dropna(subset=["over", "under", "line"]).copy()
    b["who"], b["date"], b["o"], b["u"] = b.player.map(plain), pd.to_datetime(b.date.astype(str)), decimal(b.over), decimal(b.under)
    b = b[b.o.between(1.2, 6) & b.u.between(1.2, 6) & (1 / b.o + 1 / b.u).between(1, 1.2)]; b["fair"] = (1 / b.o) / (1 / b.o + 1 / b.u)
    fair = b[b.book != 30].groupby(["date", "who", "line"]).fair.mean().reset_index()   # 30 = opening lines, 15 = average: neither can be bet
    return b[~b.book.isin([15, 30])][["date", "who", "line", "book", "o", "u"]], fair


def blend(fair, p, c):
    """Chance of the over from the books' and the model's, weights c fitted on even seasons."""
    return 1 / (1 + np.exp(-(c[0] + c[1] * logit(fair) + c[2] * (logit(p) - logit(fair)))))


def sides(r):
    return pd.concat([r.assign(side="over", dec=r.o, model=r.p, blend=r.mix), r.assign(side="under", dec=r.u, model=1 - r.p, blend=1 - r.mix, fair=1 - r.fair)])


def book_props(tr, p, k):
    """One row per player, line and side: the model's chance, the books' no-vig chance, the best price among real books (and Polymarket this season)."""
    p, out = p[p.season >= 2024], []
    for y in (2024, 2026, None):   # even seasons are predicted by models that never saw them; odd ones by the full even-season model
        m, w = fit_prop(tr[tr.season != y], k); x = p[p.season == y] if y else p[p.season % 2 == 1]
        x = x[["game_id", "season", "phase", "date", "name", "y_" + k, "sd_" + k]].assign(q=m.predict(x[prop_cols(k)])); x["w"] = [w] * len(x); out.append(x)
    x = pd.concat(out); x["who"] = x.name.map(plain)
    b = pd.concat([pd.read_csv(f) for f in glob.glob(f"{D}/book_props_*.csv.gz")]); r, fair = book_lines(b[b.stat == k])
    M = pd.concat([pd.read_csv(f) for f in glob.glob(f"{D}/us_prices/*.csv.gz")]); M = M[M.type == {"pts": "player_points", "reb": "player_rebounds", "ast": "player_assists", "fg3": "player_threes"}[k]].dropna(subset=["l_0.25", "s_0.25"])
    a, c = M["l_0.25"] / 100, M["s_0.25"] / 100
    M = pd.DataFrame(dict(date=pd.to_datetime(M.event.str[-10:]), who=M.title.str.replace(r"\s+\d+\+.*", "", regex=True).map(plain), line=M.line - .5, book=0,
                          o=1 / (a + .0695 * a * (1 - a)), u=1 / (c + .0695 * c * (1 - c))))
    r = pd.concat([r, M]).merge(fair, on=["date", "who", "line"]).merge(x, on=["date", "who"])
    r = pd.concat([z.assign(p=prob_at_least(np.floor(z.line) + 1, z.q.to_numpy(), z["sd_" + k].to_numpy(), z.w.iloc[0])) for _, z in r.groupby("season")], ignore_index=True)
    r = r[r.line % 1 == .5]   # whole-number lines can push; books mostly hang half points
    L = r.drop_duplicates(["game_id", "who", "line"]); e = L[L.season % 2 == 0]
    from sklearn.linear_model import LogisticRegression
    X = lambda z: np.c_[logit(z.fair), logit(z.p) - logit(z.fair)]
    m = LogisticRegression(C=1e6).fit(X(e), e["y_" + k] > e.line); c = [m.intercept_[0], *m.coef_[0]]; r["mix"] = blend(r.fair, r.p, c)
    S = sides(r); S["win"] = np.where(S.side == "over", S["y_" + k] > S.line, S["y_" + k] < S.line); S["stat"] = k
    S[["c0", "c1", "c2"]] = c
    return S[["season", "phase", "date", "game_id", "who", "stat", "line", "book", "side", "dec", "model", "blend", "fair", "win", "c0", "c1", "c2"]]


def bets(S, by, edge=.05, sure=0., venue=None):
    """Best price for each player and stat, one bet at most, where the expected return is at least `edge`."""
    if venue is not None: S = S[(S.book == 0) == (venue == "polymarket")]
    S = S.assign(ev=S[by] * S.dec - 1); S = S[S.dec.between(1.25, 5)].sort_values("ev").drop_duplicates(["game_id", "who", "stat"], keep="last")
    return S[(S.ev >= edge) & (S[by] >= sure)].assign(pnl=lambda z: z.win * z.dec - 1)


if __name__ == "__main__":
    score(*features(*load()))
