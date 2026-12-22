"""NFL hot streaks: how long do they last, what ends them, and does the market already know? (nflverse weekly stats, 2006-2026)
For each unit (team offense, team defense, QB, receiver) and game, using only earlier games:
  base   expected level: season to date before the last 3 games, shrunk to a half-regressed last season
  heat   last-3-game average minus base; hot = top 20% of heat for that unit type (cut set on 2007-19)
Sign is flipped for defenses, so up is always good. Bars set before running: spreads/totals 54%+ with z >= 2 and both eras above 52.4%;
props +3c, t >= 2, both halves of 2026 positive (nfl_thin.report).
Usage: python models/nfl/tests/nfl_streaks.py [folder with cached nflverse files]"""
import os, re, sys
import numpy as np, pandas as pd
sys.path.insert(0, "models/nfl/tests"); sys.path.insert(0, "models/nfl")
import nfl_thin as T
NV = "https://github.com/nflverse/nflverse-data/releases/download"
SRC = sys.argv[1] if len(sys.argv) > 1 else None
K = 4          # games of weight on the prior
OLD = {"OAK": "LV", "SD": "LAC", "STL": "LA"}


def weekly(kind):
    f = lambda y: f"{SRC}/{kind[0]}{y}.csv" if SRC else f"{NV}/stats_{kind}/stats_{kind}_week_{y}.csv"
    return pd.concat([pd.read_csv(f(y), low_memory=False) for y in range(2006, 2027)], ignore_index=True)


def games():
    g = pd.read_csv("data/nfl/games.csv.gz")
    g = g[g.season >= 2006].replace({"home_team": OLD, "away_team": OLD})
    if SRC:   # newest scores and lines
        g = pd.read_csv(f"{SRC}/games.csv"); g = g[g.season >= 2006].replace({"home_team": OLD, "away_team": OLD})
    h = g.assign(team=g.home_team, opp=g.away_team, home=1, line=g.spread_line, margin=g.result, pts=g.home_score, rest=g.home_rest)
    a = g.assign(team=g.away_team, opp=g.home_team, home=0, line=-g.spread_line, margin=-g.result, pts=g.away_score, rest=g.away_rest)
    t = pd.concat([h, a]); t["implied"] = (t.total_line + t.line) / 2
    t["wind"] = t.wind.fillna(0)
    return t[["season", "week", "team", "opp", "game_id", "game_type", "home", "line", "margin", "pts", "implied", "total_line", "total", "rest", "wind"]]


def add_form(d, unit, cols, k=K):
    """base/last3/heat for each column, from earlier games only."""
    d = d.sort_values([unit, "season", "week"]).reset_index(drop=True)
    d["n"] = d.groupby([unit, "season"]).cumcount()
    s = d.groupby([unit, "season"])
    for c in cols:
        lg = d.groupby("season")[c].mean(); m = s[c].mean()
        last = pd.Series([m.get((u, y - 1), np.nan) for u, y in zip(d[unit], d.season)])
        league = d.season.map(lambda y: lg.get(y - 1, lg.iloc[0]))
        prior = (last * .5 + league * .5).fillna(league)
        tot = s[c].cumsum() - d[c]; l3 = s[c].transform(lambda x: x.shift().rolling(3).sum())
        d["base_" + c] = (k * prior + tot - l3) / (k + d.n - 3)
        d["l3_" + c] = l3 / 3; d["heat_" + c] = d["l3_" + c] - d["base_" + c]
        d["exp_" + c] = (k * prior + tot) / (k + d.n)
    return d


def add_next(d, sched, unit):
    """zero rows for the coming week, so add_form gives each unit's form going into it (add_form never uses a row's own stats)"""
    last = d[d.season == 2026].sort_values("week").groupby(unit).tail(1)
    last = last[last.week >= sched.week.iloc[0] - 2]   # played last week, or the week before a bye; drops the injured
    rows = last[["season", "team"] + ([unit, "player_display_name"] if unit != "team" else [])].merge(sched[["season", "week", "team"]], on=["season", "team"])
    return pd.concat([d, rows], ignore_index=True).fillna({c: 0 for c in d.columns if pd.api.types.is_numeric_dtype(d[c])})


def split(d):
    """(played games, coming week)"""
    return d[d.margin.notna()].reset_index(drop=True), d[d.margin.isna()]


def streak(d, unit, c):
    """games in a row above the level expected before each game, this season, going into this game"""
    hit = (d[c] > d["exp_" + c]).values; out = np.zeros(len(d), int); key = (d[unit].astype(str) + d.season.astype(str)).values
    for i in range(1, len(d)):
        out[i] = out[i - 1] + 1 if key[i] == key[i - 1] and hit[i - 1] else 0
    return out


def ols(X, y):
    X = np.column_stack([np.ones(len(X)), X]); b, *_ = np.linalg.lstsq(X, y, rcond=None)
    r = y - X @ b; return b, b / np.sqrt(np.diag(np.linalg.pinv(X.T @ X)) * r.var())


def auc(p, y):
    r = pd.Series(p).rank(); n1 = y.sum(); return (r[y.astype(bool)].sum() - n1 * (n1 + 1) / 2) / (n1 * (len(y) - n1))


def describe(name, d, unit, c):
    d = d[d["heat_" + c].notna()].copy(); d["st"] = d["streak"]
    cut = d[d.season < 2020]["heat_" + c].quantile(.8); hot = d[d["heat_" + c] >= cut]
    b, t = ols(d[["base_" + c, "heat_" + c]].values, d[c].values)
    print(f"\n{name}: {len(d):,} games, {len(hot):,} hot | keep per unit of heat {b[2]:.2f} (t {t[2]:.1f}), base weight {b[1]:.2f}"
          f"\n  hot: base {hot['base_'+c].mean():.3f}, last 3 {hot['l3_'+c].mean():.3f}, next {hot[c].mean():.3f}; next below last-3 {(hot[c] < hot['l3_'+c]).mean():.0%}, below base {(hot[c] < hot['base_'+c]).mean():.0%} (everyone {(d[c] < d['base_'+c]).mean():.0%})")
    print("  miss rate by streak length: " + ", ".join(f"{k}{'+' if k == 6 else ''}: {1-(x[c] > x['exp_'+c]).mean():.0%} ({len(x)})" for k, x in d.groupby(d.st.clip(upper=6))))
    return hot, cut


def drivers(name, hot, c, feats):
    """what predicts a hot unit falling below its base: fit 2007-19, check 2020-26"""
    h = hot.dropna(subset=feats + [c]); X = h[feats].astype(float); y = (h[c] < h["base_" + c]).astype(float).values
    tr = (h.season < 2020).values; Z = ((X - X[tr].mean()) / X[tr].std()).values
    b, t = ols(Z[tr], y[tr]); p = np.column_stack([np.ones(len(Z)), Z]) @ b
    q = pd.qcut(p[~tr], 3, labels=False); y2 = y[~tr]
    print("  drop drivers (pts per 1 sd, t): " + ", ".join(f"{f} {100*bb:+.1f} ({tt:.1f})" for f, bb, tt in zip(feats, b[1:], t[1:])))
    print(f"  2020-26 check: AUC {auc(p[~tr], y2):.3f}; drop rate low/mid/high risk " + "/".join(f"{y2[q == i].mean():.0%}" for i in range(3)) + f" (n {len(y2)})")
    return b, X[tr].mean(), X[tr].std()


def fair(hist, pred, line, tol):
    """chance of reaching the line: how often receivers/QBs with a similar forecast got there before 2026"""
    x = hist[(hist.pred - pred).abs() <= tol]; return (x.y >= line).mean() if len(x) >= 200 else np.nan


def props(q, w):
    """2026 Polymarket US player props, nearest-to-50c rung per player"""
    norm = lambda s: re.sub(r"\b(jr|sr|ii|iii|iv)\b|[^a-z ]", "", str(s).lower()).strip()
    d = T.load(); d = d[d.type.isin(["player_receptions", "player_receiving_yards", "player_passing_yards"])].copy()
    d["player"] = d.title.str.extract(r"^(.*?) \d+\+")[0].fillna("").map(norm)
    for typ, x, c, tol, heat2 in (("receptions", w, "receptions", .3, "heat_crate"), ("receiving_yards", w, "receiving_yards", 5, "heat_crate"), ("passing_yards", q, "passing_yards", 8, "heat_tdr")):
        x = x[x["heat_" + c].notna() & x.implied.notna()].copy()
        if c != "passing_yards": x = x[x.exp_receptions >= 2.5]
        F = ["base_" + c, "heat_" + c, "implied", "line"]; tr = x.season < 2026
        b, _ = ols(x.loc[tr, F].values, x.loc[tr, c].values); x["pred"] = b[0] + x[F].values @ b[1:]; x["y"] = x[c]
        cut = x[x.season < 2020]["heat_" + c].quantile(.8); cut2 = x[x.season < 2020][heat2].quantile(.67); hist = x[tr]
        now = x[x.season == 2026].assign(player=lambda z: z.player_display_name.map(norm)).drop_duplicates(["game_id", "player"]).set_index(["game_id", "player"])
        for h in ("24", "1"):
            rows = []
            for key, r3 in d[d.type == "player_" + typ].groupby(["game_id", "player"]):
                if key not in now.index: continue
                r = T.nearest(r3, h)
                if r is None or not 25 <= r["l_" + h] <= 75: continue
                m = now.loc[key]
                rows.append((key[0], r["l_" + h], r["s_" + h], r.won, m["heat_" + c] >= cut, m[heat2] >= cut2, m.get("l3_receptions", 0) >= 8, 100 * fair(hist, m.pred, r.line, tol), m["heat_" + c] <= -cut))
            b_ = pd.DataFrame(rows, columns=["game_id", "l", "s", "won", "hot", "eff", "big", "fair", "cold"])
            un = lambda z: pd.DataFrame({"game_id": z.game_id, "cents": z.s, "won": 1 - z.won}); ov = lambda z: pd.DataFrame({"game_id": z.game_id, "cents": z.l, "won": z.won})
            n = f"{typ} {h}h: "
            T.report(n + "hot, under", un(b_[b_.hot])); T.report(n + "hot, over", ov(b_[b_.hot])); T.report(n + "hot on efficiency, under", un(b_[b_.hot & b_.eff]))
            T.report(n + "cold, over", ov(b_[b_.cold]))
            if c == "receptions": T.report(n + "8+ catches last 3, under", un(b_[b_.big]))
            T.report(n + "forecast 6c+ under price, under", un(b_[100 - b_.fair - b_.s >= 6])); T.report(n + "forecast 6c+ over price, over", ov(b_[b_.fair - b_.l >= 6]))


RULES = []
def market(name, win, season):
    """win: 1/0/nan(push)"""
    ok = win.notna(); w, s = win[ok], season[ok]
    if len(w) < 50: return
    a, b = w[s < 2020].mean(), w[s >= 2020].mean(); z = (w.mean() - .5) * 2 * np.sqrt(len(w))
    RULES.append((name, len(w), w.mean(), z, a, b, w.mean() >= .54 and z >= 2 and min(a, b) > .524))


def wl(x): return pd.Series(np.where(x == 0, np.nan, x > 0), index=x.index).where(x.notna()).astype(float)


if __name__ == "__main__":
    G = games(); t = weekly("team"); p = weekly("player")
    for x in (t, p): x["team"] = x.team.replace(OLD); x["opponent_team"] = x.opponent_team.replace(OLD)
    t["plays"] = t.attempts + t.sacks_suffered + t.carries
    t["epa"] = (t.passing_epa.fillna(0) + t.rushing_epa.fillna(0)) / t.plays
    t["to"] = t.passing_interceptions + t.sack_fumbles_lost + t.rushing_fumbles_lost + t.receiving_fumbles_lost
    todo = G[(G.season == 2026) & G.margin.isna()]; sched = todo[todo.week == todo.week.value_counts().loc[lambda c: c > 8].index.min()]   # the coming full week
    t = add_next(t[["season", "week", "team", "epa", "to", "passing_20"]], sched, "team").merge(G, on=["season", "week", "team"]).drop_duplicates(["season", "week", "team"])
    o = add_form(t, "team", ["epa", "to", "passing_20", "pts"])
    dd = t.assign(depa=-t.epa, takeaways=t.to, team=t.opp, opp=t.team, line=-t.line, home=1 - t.home, allowed=-t.pts)
    dd["implied_opp"] = t.implied.values
    df = add_form(dd, "team", ["depa", "takeaways", "allowed"])
    o = o.merge(df[["season", "week", "team", "exp_depa"]].rename(columns={"team": "opp", "exp_depa": "opp_d"}), on=["season", "week", "opp"])
    df = df.merge(o[["season", "week", "team", "exp_epa"]].rename(columns={"team": "opp", "exp_epa": "opp_o"}), on=["season", "week", "opp"])
    o = o.sort_values(["team", "season", "week"]).reset_index(drop=True); df = df.sort_values(["team", "season", "week"]).reset_index(drop=True)
    o["streak"], df["streak"] = streak(o, "team", "epa"), streak(df, "team", "depa")
    ctx = o[["season", "week", "team", "opp", "game_id", "home", "line", "margin", "pts", "implied", "total_line", "total", "rest", "wind", "opp_d"]]
    o, no = split(o); df, nd = split(df)
    ho, co = describe("TEAM OFFENSE (EPA a play)", o, "team", "epa")
    drivers("offense", ho, "epa", ["heat_epa", "base_epa", "heat_to", "heat_passing_20", "opp_d", "home", "rest", "wind", "streak"])
    hd, cd = describe("TEAM DEFENSE (EPA a play allowed, flipped)", df, "team", "depa")
    drivers("defense", hd, "depa", ["heat_depa", "base_depa", "heat_takeaways", "opp_o", "home", "streak"])
    q = p[(p.position == "QB") & (p.attempts >= 15)].copy(); q["db"] = q.attempts + q.sacks_suffered
    q["qepa"] = q.passing_epa / q.db; q["tdr"] = q.passing_tds / q.attempts; q["intr"] = q.passing_interceptions / q.attempts; q["cpoe"] = q.passing_cpoe.fillna(0)
    q = q[["season", "week", "team", "player_id", "player_display_name", "qepa", "tdr", "intr", "cpoe", "passing_yards"]]
    q = add_next(q, sched, "player_id").merge(ctx, on=["season", "week", "team"])
    q = add_form(q, "player_id", ["qepa", "tdr", "intr", "cpoe", "passing_yards"]); q["streak"] = streak(q, "player_id", "qepa")
    q, nq = split(q); hq, cq = describe("QB (EPA a dropback)", q, "player_id", "qepa")
    drivers("qb", hq, "qepa", ["heat_qepa", "base_qepa", "heat_tdr", "heat_intr", "heat_cpoe", "opp_d", "home", "wind", "streak"])

    w = p[p.position.isin(["WR", "TE"]) & (p.targets > 0)].copy()
    al = p[p.position.isin(["WR", "TE"])].groupby(["season", "week", "opponent_team"]).receptions.sum().reset_index().rename(columns={"opponent_team": "team", "receptions": "al"})
    al = add_form(al, "team", ["al"])[["season", "week", "team", "exp_al"]].rename(columns={"team": "opp"})
    w["crate"] = w.receptions / w.targets
    w = w[["season", "week", "team", "player_id", "player_display_name", "receptions", "targets", "target_share", "crate", "receiving_yards", "receiving_tds"]]
    w = add_next(w, sched, "player_id").merge(ctx, on=["season", "week", "team"]).merge(al, on=["season", "week", "opp"], how="left")
    w["target_share"] = w.target_share.fillna(0)
    w = add_form(w, "player_id", ["receptions", "targets", "target_share", "crate", "receiving_yards", "receiving_tds"]); w["streak"] = streak(w, "player_id", "receptions")
    w, nw = split(w); reg = w[w.exp_receptions >= 3.5]
    hw, cw = describe("RECEIVERS averaging 3.5+ catches (catches)", reg, "player_id", "receptions")
    drivers("wr", hw, "receptions", ["heat_targets", "heat_crate", "base_receptions", "exp_al", "implied", "line", "home", "wind", "streak"])
    v = w[(w.l3_receptions >= 8)]
    print(f"  8+ catches a game over last 3 ({len(v)}): last 3 {v.l3_receptions.mean():.1f}, season before that {v.base_receptions.mean():.1f}, next {v.receptions.mean():.1f}; "
          f"next game 8+ {(v.receptions >= 8).mean():.0%}, 5 or fewer {(v.receptions <= 5).mean():.0%}")
    hi = v.heat_targets >= v.heat_targets.median(); print(f"    next game change from last 3 by opp catches allowed low/high: " + "/".join(f"{x.receptions.mean() - x.l3_receptions.mean():+.1f}" for _, x in v.groupby(v.exp_al > v.exp_al.median())))
    bw, tw = ols(reg.dropna(subset=["heat_targets", "exp_al", "implied"])[["base_receptions", "heat_targets", "heat_crate"]].values, reg.dropna(subset=["heat_targets", "exp_al", "implied"]).receptions.values)
    print(f"    hot targets keep {bw[2]:.2f} catches per extra target (t {tw[2]:.1f}); hot catch rate +10 pts keeps {bw[3]/10:.2f} catches (t {tw[3]:.1f})")

    # ---- market: fade / follow at the close
    def sides(name, x):
        x = x[x.line.notna() & x.margin.notna()]
        market(f"fade {name} on the spread", 1 - wl(x.margin - x.line), x.season)
        market(f"fade {name}: team total under", 1 - wl(x.pts - x.implied) if "D" != name[-1] else wl(x.pts - x.implied), x.season)
    for nm, x, c in (("hot offense", ho, "epa"), ("hot QB", hq, "qepa")):
        sides(nm, x); sides(nm + ", 3+ streak", x[x.streak >= 3]); sides(nm + ", tough defense next", x[x.opp_d >= o.opp_d.quantile(.75)])
        market(f"{nm}: game under", 1 - wl(x.total - x.total_line), x.season)
    sides("hot offense from few turnovers", ho[ho.heat_to <= ho.heat_to.quantile(.33)]); sides("hot QB from TD rate", hq[hq.heat_tdr >= hq.heat_tdr.quantile(.67)])
    x = hd; market("fade hot defense on the spread", 1 - wl(x.margin * 0 + (-x.margin) - x.line), x.season)
    for nm, x in (("hot defense", hd), ("hot defense from takeaways", hd[hd.heat_takeaways >= hd.heat_takeaways.quantile(.67)]), ("hot defense, strong offense next", hd[hd.opp_o >= df.opp_o.quantile(.75)])):
        market(f"{nm}: opponent team total over", wl(x.pts - x.implied_opp), x.season); market(f"{nm}: game over", wl(x.total - x.total_line), x.season)
    print("\nMARKET (closing lines): " + f"{len(RULES)} rules, {sum(r[-1] for r in RULES)} pass")
    for r in sorted(RULES, key=lambda r: -abs(r[3]))[:8]: print(f"  {r[0]:52s} n {r[1]:5d} {r[2]:.1%} z {r[3]:+.1f}  2007-19 {r[4]:.1%}  2020-26 {r[5]:.1%}")
    print(f"\nCOMING WEEK (week {sched.week.iloc[0]}): hot units")
    show = lambda x, c: "; ".join(f"{getattr(z, 'player_display_name', z.team)} v {z.opp} {getattr(z, 'l3_' + c):.2f} (base {getattr(z, 'base_' + c):.2f})" for z in x.sort_values("heat_" + c, ascending=False).head(8).itertuples())
    print("  offense: " + show(no[no.heat_epa >= co], "epa")); print("  defense: " + show(nd[nd.heat_depa >= cd], "depa")); print("  QB: " + show(nq[nq.heat_qepa >= cq], "qepa"))
    cr = w[w.season < 2020].heat_crate.quantile(.67); nw = nw[(nw.exp_receptions >= 3) & (nw.heat_receptions >= cw)]
    print("  receivers, hot on catch rate: " + show(nw[nw.heat_crate >= cr], "receptions")); print("  receivers, hot on targets: " + show(nw[nw.heat_crate < cr], "receptions"))
    print("\nPROPS (Polymarket US, 2026, after fees)"); props(q, w)
    print(f"{len(T.RESULTS)} rules, {sum(r[-1] for r in T.RESULTS)} pass")
