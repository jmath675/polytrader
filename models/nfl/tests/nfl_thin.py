"""Four NFL ideas on real Polymarket US prices, 2026 season (data/nfl/us_prices, see models/nfl/us_prices.py).
Every bet buys at the displayed price h hours before kickoff plus the API taker fee and is held to settlement; no fair value or signal
uses anything later than the bet time, except where a rule says so. Profit is cents per $1 contract; t is clustered by game.
Bar set before running: +3c, t >= 2, both halves of the season positive.
  1 news       QB change, final injury report, game-day inactives: bet the side it helps on the main spread
  2 derivs     team totals, first-half totals/spreads: fair value from the main lines + similar games since 2010; buy when 3c/6c+ too cheap
  3 early      our model against early main totals (and spreads)
  4 props      receivers' and backs' overs when a regular teammate is out
Usage: python models/nfl/tests/nfl_thin.py"""
import glob, os, re, sys
import numpy as np, pandas as pd
sys.path.insert(0, "models/nfl")
import predict as N
FEE = 0.0695
SD_M, SD_T = 12.9, 13.5   # spread of results around the model, 2020-25


def load():
    fs = sorted(glob.glob("data/nfl/us_prices/*.csv.gz"))
    d = pd.concat([pd.read_csv(f).assign(game_id=os.path.basename(f)[:-7]) for f in fs], ignore_index=True)
    return d[d.won.isin([0, 1])]


def pnl(cents, won):
    """Cents per contract after the fee."""
    p = cents / 100
    return 100 * (won - p - FEE * p * (1 - p))


RESULTS = []
def report(name, b):
    """b: game_id, cents, won (for the side bought)."""
    b = b[b.cents.between(5, 95)]
    if len(b) < 10:
        print(f"{name:52s} only {len(b)} bets"); return
    x = pnl(b.cents, b.won); g = x.groupby(b.game_id).agg(["sum", "size"])
    m = x.mean(); se = np.sqrt(((g["sum"] - m * g["size"]) ** 2).sum()) / len(x)
    wk = b.game_id.str[5:7].astype(int); h1, h2 = x[wk <= 8].mean(), x[wk > 8].mean()
    ok = m >= 3 and m / se >= 2 and h1 > 0 and h2 > 0
    RESULTS.append((name, len(b), len(g), m, m / se, h1, h2, ok))
    print(f"{name:52s} {len(b):5d} bets {len(g):3d} games  win {b.won.mean():.1%} paid {b.cents.mean():4.1f}c  {m:+5.1f}c t {m/se:+.1f}  halves {h1:+.1f}/{h2:+.1f}{'  <== PASS' if ok else ''}")


def main_line(rungs, h, sign=1):
    """Line where the long side is a 50/50 bet at time h, by interpolating mid prices."""
    x = rungs[[f"l_{h}", f"s_{h}"]].astype(float); mid = (x[f"l_{h}"] + 100 - x[f"s_{h}"]) / 2
    ok = mid.between(15, 85) & ((x[f"l_{h}"] + x[f"s_{h}"]) <= 112)
    if ok.sum() < 2: return np.nan
    o = np.argsort(sign * mid[ok].values); m, l = (sign * mid[ok].values)[o], rungs.line[ok].values[o]
    return np.interp(sign * 50, m, l) if m[0] <= sign * 50 <= m[-1] else np.nan


def nearest(rungs, h):
    """The rung priced closest to 50c at time h."""
    x = rungs[(rungs[f"l_{h}"] + rungs[f"s_{h}"]) <= 112]
    return None if x.empty else x.loc[(x[f"l_{h}"] - x[f"s_{h}"]).abs().idxmin()]


def buy(r, h, long):
    return (r[f"l_{h}"], r.won) if long else (r[f"s_{h}"], 1 - r.won)


# ---------------------------------------------------------------- 2 derivatives
def similar(hist_x, hist_y, bw):
    """P(y > line) among past games with implied x near ours."""
    def f(x, line):
        w = np.exp(-0.5 * ((hist_x - x) / bw) ** 2)
        return (w * (hist_y > line)).sum() / w.sum()
    return f


def derivs(d, g):
    h1 = pd.read_csv("data/nfl/half_scores.csv.gz")
    p = g[(g.season >= 2010) & (g.season <= 2025)].dropna(subset=["spread_line", "total_line"]).merge(h1.drop(columns="season"), on="game_id")
    hs, as_ = (p.total_line + p.spread_line) / 2, (p.total_line - p.spread_line) / 2
    team = similar(np.r_[hs, as_], np.r_[p.home_score, p.away_score], 1.0)
    teamh = similar(np.r_[hs, as_], np.r_[p.home_h1, p.away_h1], 1.0)
    tot1 = similar(p.total_line.values, (p.home_h1 + p.away_h1).values, 1.5)
    mar1 = similar(-p.spread_line.values, (p.away_h1 - p.home_h1).values, 1.5)   # away margin against away implied margin
    for h in ("24", "3"):
        rows = []
        for gid, x in d.groupby("game_id"):
            T = main_line(x[x.type == "team_full_game_total"], h); A = main_line(x[x.type == "team_full_game_spread"], h)
            if np.isnan(T) or np.isnan(A): continue
            am = -A                                # away line -3 means away expected to win by 3
            for r in x[x.type.isin(["team_points_full_game_total", "team_first_half_total", "game_first_half_total", "team_first_half_spread"])].itertuples():
                l, s = getattr(r, "l_" + h), getattr(r, "s_" + h)
                if not (l == l and s == s) or l + s > 112: continue
                if r.type.startswith("team") and "total" in r.type:
                    m = re.search(r"-tt(?:1h)?-([a-z]+)-", r.slug)
                    if not m: continue
                    away = r.game_id.split("_")[2].lower(); imp = (T + (am if m[1][:2] == away[:2] and m[1] != {"la": "lar"}.get(home := r.game_id.split("_")[3].lower(), home) else -am)) / 2
                    f = (team if "full" in r.type else teamh)(imp, r.line)
                elif r.type == "game_first_half_total": f = tot1(T, r.line)
                else: f = mar1(am, -r.line)
                rows.append((gid, r.type, r.line, f, l, s, r.won))
        b = pd.DataFrame(rows, columns=["game_id", "type", "line", "fair", "l", "s", "won"])
        if b.empty: continue
        b["el"] = 100 * b.fair - b.l - 100 * FEE * b.l / 100 * (1 - b.l / 100); b["es"] = 100 * (1 - b.fair) - b.s - 100 * FEE * b.s / 100 * (1 - b.s / 100)
        print(f"  [{h}h] fair-value check: avg fair {b.fair.mean():.3f}, avg won {b.won.mean():.3f}, Brier fair {((b.fair-b.won)**2).mean():.4f} vs price {(((b.l+100-b.s)/200-b.won)**2).mean():.4f}")
        for t, x in b.groupby("type"):
            for e in (3, 6):
                a, z = x[x.el >= e], x[x.es >= e]
                report(f"2 {t} {e}c+ cheap, {h}h", pd.concat([pd.DataFrame({"game_id": a.game_id, "cents": a.l, "won": a.won}), pd.DataFrame({"game_id": z.game_id, "cents": z.s, "won": 1 - z.won})]))


# ---------------------------------------------------------------- 1 news and 3 model
def side_bets(d, pick, h, kind="team_full_game_spread"):
    """pick {game_id: True = long (away / over)}; h may be a dict per game."""
    rows = []
    for gid, x in d[(d.type == kind) & d.game_id.isin(pick)].groupby("game_id"):
        hh = h[gid] if isinstance(h, dict) else h
        r = nearest(x, hh)
        if r is not None: rows.append((gid, *buy(r, hh, pick[gid]), buy(r, "0", pick[gid])[0]))
    b = pd.DataFrame(rows, columns=["game_id", "cents", "won", "last"])
    if len(b): print(f"{'':10s}price moved {(b['last'] - b.cents).mean():+.1f}c our way by kickoff")
    return b


def players():
    ids = pd.read_csv(f"{N.NV}/players/players.csv", usecols=["gsis_id", "pfr_id", "display_name"]).dropna().drop_duplicates("pfr_id")
    sn = pd.read_csv(f"{N.NV}/snap_counts/snap_counts_2026.csv").merge(ids, left_on="pfr_player_id", right_on="pfr_id")
    sn["share"] = sn[["offense_pct", "defense_pct"]].max(axis=1)
    inj = pd.read_csv(f"{N.NV}/injuries/injuries_2026.csv")
    return ids, sn, inj[inj.report_status.notna()].drop_duplicates(["week", "team", "gsis_id"])


def usual(sn, week):
    """{(team, player id): snap share over the team's last 4 games before this week, absences counted as 0}"""
    s = sn[(sn.week < week) & (sn.week >= week - 5)]
    n = s.groupby("team").week.nunique().clip(upper=4)
    wk = s.groupby("team").week.apply(lambda w: set(sorted(w.unique())[-4:]))
    s = s[[w in wk[t] for w, t in zip(s.week, s.team)]]
    return (s.groupby(["team", "gsis_id"]).share.sum() / s.groupby("team").week.nunique().reindex(s.team.unique()).rename_axis("team")).dropna()


def absences(g26, sn, inj):
    """Per game and team: [(player, position, usual share, 'report' or 'inactive')] for non-QBs who are out."""
    out, played = {}, set(zip(sn.week, sn.team, sn.gsis_id))
    for wk, gs in g26.groupby("week"):
        if wk < 3: continue
        u = usual(sn, wk); I = inj[inj.week == wk]
        for r in I.itertuples():
            sh = u.get((r.team, r.gsis_id), 0)
            if r.position == "QB" or sh < 0.4: continue
            how = "report" if r.report_status in ("Out", "Doubtful") else "inactive" if (wk, r.team, r.gsis_id) not in played else None
            if how: out.setdefault((wk, r.team), []).append((r.gsis_id, r.position, sh, how))
    return out


def news(d, g26, ab):
    net = lambda r, how: sum(p[2] for p in ab.get((r.week, r.home_team), []) if p[3] == how) - sum(p[2] for p in ab.get((r.week, r.away_team), []) if p[3] == how)
    for how, hs in (("report", ("36", "24")), ("inactive", ("1.5", "1.25", "1"))):
        for cut in (0.5, 1.0):
            v = {r.game_id: net(r, how) for r in g26.itertuples()}; pick = {k: x > 0 for k, x in v.items() if abs(x) >= cut}   # home more hurt: back away
            for h in hs: report(f"1 {how}: {cut}+ more regulars out, {h}h", side_bets(d, pick, h))
    # QB changes, timed by the twice-daily depth-chart snapshots
    dc = pd.read_csv(f"{N.NV}/depth_charts/depth_charts_2026.csv", usecols=["dt", "team", "gsis_id", "pos_abb", "pos_rank"])
    dc = dc[(dc.pos_abb == "QB") & (dc.pos_rank == 1)].drop_duplicates(["dt", "team"]); dc["dt"] = pd.to_datetime(dc.dt)
    qb = pd.read_csv(N.QB_HIST); long = pd.concat([g26.assign(team=g26[s + "_team"], qb=g26[s + "_qb_id"], side=s) for s in ("home", "away")]).sort_values("gameday")
    long["prev"] = long.groupby("team").qb.shift(); long["pday"] = long.groupby("team").gameday.shift()
    c = long[(long.qb != long.prev) & long.prev.notna()].copy()
    c["home_qb"], c["away_qb"] = c.qb, c.prev; new, old = N.qb_values(c, qb, g26.pipe(lambda x: ALL)); c["dv"] = np.array(new) - np.array(old)
    start = pd.to_datetime(c.gameday.dt.strftime("%Y-%m-%d ") + c.gametime).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    pick, when, grid = {}, {}, [float(k[2:]) for k in d.columns if k.startswith("l_")]
    for r, st in zip(c.itertuples(), start):
        x = dc[(dc.team == r.team) & (dc.gsis_id == r.qb) & (dc.dt > pd.Timestamp(r.pday, tz="UTC") + pd.Timedelta(hours=36)) & (dc.dt < st)]
        if x.empty or abs(r.dv) < 0.03: continue
        lead = (st - x.dt.min()).total_seconds() / 3600; h = max([k for k in grid if k <= lead], default=0)
        pick[r.game_id] = (r.dv > 0) == (r.side == "away"); when[r.game_id] = f"{h:g}"
    print("  QB changes with a dated chart move:", len(pick), "of", len(c)); report("1 QB change: bet at the next price after the chart moves", side_bets(d, pick, when))


def model(d, g):
    qb = pd.read_csv(N.QB_HIST); x = g[g.season >= 2023].copy(); x["mph"] = np.where(x.indoor == 1, 0, N.CALM)   # no forecast days ahead
    lg = pd.concat([x.assign(team=x[s + "_team"], qb=x[s + "_qb_id"], side=s) for s in ("home", "away")]).sort_values(["gameday", "game_id"])
    lg["last"] = lg.groupby("team").qb.shift().fillna(lg.qb)   # last game's starter: the injury report isn't out 5 days ahead
    for s in ("home", "away"): x[f"{s}_qb_exp"] = x.game_id.map(lg[lg.side == s].set_index("game_id")["last"])
    x["home_qbv"], x["away_qbv"] = N.qb_values(x.assign(home_qb=x.home_qb_id, away_qb=x.away_qb_id), qb, x)
    x["home_qbx"], x["away_qbx"] = N.qb_values(x.assign(home_qb=x.home_qb_exp, away_qb=x.away_qb_exp), qb, x)
    w = N.walk(x, 2026); m, t = dict(zip(w.game_id, w.margin)), dict(zip(w.game_id, w.points))
    # fixed Dec 22 2026, before week 16: back the model on spreads 3+ points off the Polymarket US line 5 days out
    line = {k: main_line(v, "120") for k, v in d[(d.type == "team_full_game_spread") & d.game_id.isin(m)].groupby("game_id")}
    report("3 model 3+ points off the spread, 120h", side_bets(d, {k: v > m[k] for k, v in line.items() if abs(v - m[k]) >= 3}, "120"))
    from math import erf
    phi = lambda z: 0.5 * (1 + erf(z / 2 ** 0.5))
    for kind, P, sd in (("team_full_game_total", t, SD_T), ("team_full_game_spread", m, SD_M)):
        for h in ("120", "72", "24"):
            rows = []
            for gid, x in d[(d.type == kind) & d.game_id.isin(P)].groupby("game_id"):
                r = nearest(x, h)
                if r is None: continue
                p = phi((P[gid] - r.line) / sd) if "total" in kind else phi((-P[gid] + r.line) / sd)
                rows.append((gid, 100 * p, r["l_" + h], r["s_" + h], r.won))
            b = pd.DataFrame(rows, columns=["game_id", "p", "l", "s", "won"])
            for e in (4, 8):
                a, z = b[b.p - b.l >= e], b[100 - b.p - b.s >= e]
                report(f"3 model vs {kind[15:]} {e}c+, {h}h", pd.concat([pd.DataFrame({"game_id": a.game_id, "cents": a.l, "won": a.won}), pd.DataFrame({"game_id": z.game_id, "cents": z.s, "won": 1 - z.won})]))


# ---------------------------------------------------------------- 4 props
def props(d, g26, ids, sn, ab):
    norm = lambda s: re.sub(r"\b(jr|sr|ii|iii|iv)\b|[^a-z ]", "", s.lower()).strip()
    pos = sn.sort_values("week").groupby("gsis_id").agg(position=("position", "last"))
    sk = sn[sn.position.isin(["WR", "TE", "RB", "FB"])]
    who = {(w, r.team, norm(r.display_name)): r.gsis_id for r in sk.itertuples() for w in range(r.week + 1, r.week + 6)}   # played for them in the last 5 weeks
    teams = {r.game_id: (r.week, r.home_team, r.away_team) for r in g26.itertuples()}
    p = d[d.type.isin(["player_receiving_yards", "player_receptions", "player_rushing_yards"])].copy()
    p["player"] = p.title.str.extract(r"^(.*?) \d+\+")[0].fillna("").map(norm)
    for h in ("24", "1"):
        rows = []
        for (gid, typ, pl), x in p.groupby(["game_id", "type", "player"]):
            if gid not in teams: continue
            wk, ht, at = teams[gid]
            tm = next((t for t in (ht, at) if (wk, t, pl) in who), None) 
            r = nearest(x, h)
            if tm is None or r is None or (h == "24" and any(a[0] == who[(wk, tm, pl)] and a[3] == "report" for a in ab.get((wk, tm), []))) or not 25 <= r["l_" + h] <= 75: continue
            me = who[(wk, tm, pl)]; gone = [a for a in ab.get((wk, tm), []) if a[0] != me and (h == "1" or a[3] == "report")]
            rec = sum(a[2] for a in gone if a[1] in ("WR", "TE")); rb = sum(a[2] for a in gone if a[1] in ("RB", "FB"))
            rows.append((gid, typ, pos.position.get(me), rec, rb, r["l_" + h], r["s_" + h], r.won))
        b = pd.DataFrame(rows, columns=["game_id", "typ", "pos", "rec", "rb", "l", "s", "won"])
        over = lambda x: pd.DataFrame({"game_id": x.game_id, "cents": x.l, "won": x.won}); under = lambda x: pd.DataFrame({"game_id": x.game_id, "cents": x.s, "won": 1 - x.won})
        for typ in ("player_receiving_yards", "player_receptions"):
            y = b[(b.typ == typ) & b.pos.isin(["WR", "TE"])]
            report(f"4 {typ[7:]} over, WR/TE out, {h}h", over(y[y.rec >= 0.6])); report(f"4   same, nobody out (control), {h}h", over(y[y.rec == 0])); report(f"4   {typ[7:]} under, everyone, {h}h", under(y))
        y = b[(b.typ == "player_rushing_yards") & (b.pos == "RB")]
        report(f"4 rushing_yards over, other RB out, {h}h", over(y[y.rb >= 0.4])); report(f"4   same, nobody out (control), {h}h", over(y[y.rb == 0])); report(f"4   rushing_yards under, everyone, {h}h", under(y))


if __name__ == "__main__":
    d, ALL = load(), N.load_games()
    g26 = ALL[(ALL.season == 2026) & ALL.result.notna()].copy()
    # our reading of each market must reproduce its settlement
    s = d[d.type == "team_full_game_spread"].merge(g26[["game_id", "result", "total"]], on="game_id"); t = d[d.type == "team_full_game_total"].merge(g26[["game_id", "total"]], on="game_id")
    print(f"{d.game_id.nunique()} games, {len(d):,} markets. Settlement check: spreads {((-s.result + s.line > 0) == (s.won == 1)).mean():.1%}, totals {((t.total > t.line) == (t.won == 1)).mean():.1%}")
    ids, sn, inj = players(); ab = absences(g26, sn, inj)
    news(d, g26, ab); derivs(d, ALL); model(d, ALL); props(d, g26, ids, sn, ab)
    print(f"{len(RESULTS)} rules, {sum(r[-1] for r in RESULTS)} pass the bar")
