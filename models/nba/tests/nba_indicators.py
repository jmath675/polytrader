"""NBA indicators argued for by two subagents and cut by a third (Dec 22, 2026). Usage: python models/nba/tests/nba_indicators.py [lines|us]
Set before looking at any result. Bet the strongest 20% of each indicator (cut-off from the tuning part only), one line per market, at the ask plus fee.
Tuning part: seasons 2023-24 and 2024-25 for game lines, tip-off before Nov 25 2026 for Polymarket US markets. Held back: everything later.
Pass = 100+ bets in each part, +2% ROI or better in both, t (by game) 2.7 or better on all bets (13 tests), and props still positive paying 2c more.
Who is available is known at tip-off, so game lines use the close and US markets the last price saved 15 minutes (props 30) before tip."""
import glob, sys
from collections import defaultdict, deque
import numpy as np, pandas as pd
sys.path.insert(0, "models/nba")
import predict as P

FEE, SPLIT = .0695, pd.Timestamp("2026-11-25")
ABBR = {"pho": "PHX", "uta": "UTAH", "was": "WSH"}
STAT = {"player_points": ["points"], "player_rebounds": ["offensive_rebounds", "defensive_rebounds"], "player_assists": ["assists"], "player_threes": ["three_point_field_goals_made"],
        "player_points_rebounds_assists": ["points", "offensive_rebounds", "defensive_rebounds", "assists"]}
mean = lambda v: sum(v) / len(v) if len(v) else 0.


def roi(ask, won):
    """Return per $ of a contract bought at ask (0-1) plus the taker fee. won = payout, 0-1."""
    return won / (ask + FEE * ask * (1 - ask)) - 1


def features(g, b):
    """(one row per game x team, one row per game x player). Everything comes from earlier games, except who is available."""
    rows = {k: v for k, v in b.groupby("game_id")}
    recent = defaultdict(lambda: deque(maxlen=20)); starts = defaultdict(lambda: deque(maxlen=13)); logs = defaultdict(lambda: deque(maxlen=40))
    split = defaultdict(lambda: ([], [])); seen = {}; tg = defaultdict(int); back = defaultdict(lambda: 99); played = defaultdict(list)
    last5 = defaultdict(lambda: deque(maxlen=5)); own3 = defaultdict(lambda: deque(maxlen=10)); opp3 = defaultdict(lambda: deque(maxlen=10)); long3 = defaultdict(lambda: deque(maxlen=82))
    lg, season, T, Q = deque(maxlen=1000), None, [], []
    for r in g.itertuples():
        x = rows.get(r.game_id)
        if x is None: continue
        if r.season != season: season = r.season; seen.clear(); tg.clear(); back.clear(); last5.clear(); own3.clear(); opp3.clear()
        three = {}
        for t in (r.home_id, r.away_id):
            y = x[x.team_id == t]; ids, on = y.athlete_id.values, y.play.values > 0
            if not on.any(): continue
            E = P.expected_minutes([max(mean(recent[i]), 1.) for i in ids[on]]); top = np.argsort(-E)[:8]
            load = [sum(m for d, m in played[i] if 0 < (r.day - d).days <= 4) for i in ids[on]]
            l5 = [mean([z.get(i, 0.) for z in last5[t]]) for i in ids[on]]
            gone = lambda i: tg[t] - seen[i][1] - 1 if i in seen and seen[i][0] == t else 0   # team games already missed; box scores mostly leave injured players out
            on_ids = set(ids[on]); out = [(mean(recent[i]), gone(i)) for i, (z, _) in seen.items() if z == t and i not in on_ids]
            lp = sum(a for a, _ in long3[t]) / max(sum(c for _, c in long3[t]), 1); L = sum(a for a, _ in lg) / max(sum(c for _, c in lg), 1)
            luck = lambda q, p: 3 * mean([a - p * c for a, c in q]) if len(q) >= 5 else 0.
            T.append(dict(game_id=r.game_id, team_id=t, contin=np.minimum(E, l5).sum() / 240 if len(last5[t]) == 5 else np.nan, load=E[top] @ np.array(load)[top] / E[top].sum(),
                          novel=sum(m for m, k in out if k <= 1) - sum(m for m, k in out if k >= 8), off3=luck(own3[t], lp), def3=luck(opp3[t], L)))
            three[t] = (y.three_point_field_goals_made.sum(), y.three_point_field_goals_attempted.sum())
            if r.season >= 2027:
                for i, n in zip(ids, y.athlete_display_name):
                    m, s = list(recent[i]), list(starts[i]); role = len(s) == 13 and len(set(s[-3:])) == 1 and s[-1] != (np.mean(s[:10]) > .5)
                    c, w = split[i]; gap = (mean(c) - mean(w)) * len(w) / (len(w) + 10) if c and w else 0.
                    Q.append(dict(game_id=r.game_id, team_id=t, id=i, name=n, m20=mean(m), jump=(mean(m[-3:]) - mean(m)) * role, back=gone(i) >= 5 or back[i] < 3, tax=gap, log=list(logs[i])))
        for t, o in ((r.home_id, r.away_id), (r.away_id, r.home_id)):
            if t in three and o in three: own3[t].append(three[t]); long3[t].append(three[t]); opp3[t].append(three[o]); lg.append(three[t])
            tg[t] += 1; last5[t].append(dict(zip(x.athlete_id[x.team_id == t], x.minutes[x.team_id == t])))
        blow = abs(r.home_score - r.away_score) >= 15
        for i, t, m, st, p, v in zip(x.athlete_id, x.team_id, x.minutes, x.starter, x.play, x[P.STATS].values):
            if m > 0:
                back[i] = 0 if i in seen and seen[i][0] == t and tg[t] - seen[i][1] - 2 >= 5 else back[i] + 1
                recent[i].append(m); starts[i].append(bool(st)); split[i][int(blow)].append(m); logs[i].append((m, v)); played[i] = played[i][-6:] + [(r.day, m)]
            if p > 0: seen[i] = (t, tg[t] - 1)
    return pd.DataFrame(T), pd.DataFrame(Q)


def show(name, d, thin=0.):
    """d: bets with game_id, held (bool), ask, won. Prints one line."""
    d = d[d.ask.between(.15, .85)]; d = d.assign(roi=roi(d.ask, d.won))
    def f(x):
        k = x.groupby("game_id").roi.agg(["sum", "size"]); e = k["sum"] - k["size"] * x.roi.mean()
        return len(x), x.roi.mean(), x.roi.sum() / (np.sqrt((e ** 2).sum()) + 1e-9)
    (n1, r1, _), (n2, r2, _), (n, r, t) = f(d[~d.held]), f(d[d.held]), f(d); worse = roi(d.ask + thin, d.won).mean()
    ok = min(n1, n2) >= 100 and min(r1, r2) >= .02 and t >= 2.7 and worse > 0
    print(f"{name:24s} tune {r1:+.1%} ({n1}) | held {r2:+.1%} ({n2}) | all {r:+.1%} t {t:+.1f}" + (f" | 2c worse {worse:+.1%}" if thin else "") + ("  PASS" if ok else ""))


def strongest(v, tune, share=.2):
    """+1 / -1 where |v| is in its strongest share, by a cut-off from the tuning part."""
    return np.where(v.abs() >= v[tune].abs().quantile(1 - share), np.sign(v), 0)


def us():
    """One line per game x market x player: the one nearest 50c, with both asks (0-1)."""
    u = pd.concat([pd.read_csv(f) for f in glob.glob("data/nba/us_prices/*.gz")], ignore_index=True)
    k = u.type.str.startswith("player"); u["a"], u["s"] = np.where(k, u["l_0.5"], u["l_0.25"]) / 100, np.where(k, u["s_0.5"], u["s_0.25"]) / 100
    u = u[u.a.between(.25, .75) & u.s.between(.25, .75) & (u.a + u.s < 1.12)].copy()
    k = u.type.str.startswith("player"); x = u.event.str.split("-", expand=True); u["t1"], u["t2"] = (x[i].replace(ABBR).str.upper() for i in (1, 2)); u["day"] = pd.to_datetime(u.event.str[-10:])
    u["who"] = np.where(k, u.title.str.replace(r"\s\d+\+.*", "", regex=True), np.where(u.type == "team_total_points", u.title.str.replace(r"\sover\s.*", "", regex=True), ""))
    u["off"] = (u.a - u.s).abs()
    return u.sort_values("off").drop_duplicates(["event", "type", "who"])


def main(part=""):
    g, b, L = P.load(); g = g[g.final].reset_index(drop=True); g = g[g.season >= 2022].reset_index(drop=True); b = b[b.game_id.isin(g.game_id)]
    T, Q = features(g, b); print("features built", flush=True); g2 = g.merge(L, on="game_id")
    for s in ("home", "away"): g2 = g2.merge(T.add_prefix(s[0] + "_").rename(columns={s[0] + "_game_id": "game_id", s[0] + "_team_id": s + "_id"}), on=["game_id", s + "_id"])
    if part != "us": lines(g2)
    if part != "lines": markets(g2, Q)


def lines(g2):
    base = P.model(*(z := P.load())[:2], z[2])[["game_id", "pred_margin", "pred_total"]]
    d = g2[(g2.season_type == 2)].merge(base, on="game_id"); d["held"] = d.season >= 2026; tune = ~d.held
    dif, tot = lambda c: d["h_" + c] - d["a_" + c], lambda c: d["h_" + c] + d["a_" + c]
    ys, yt = d.home_score - d.away_score + d.close_spread, d.home_score + d.away_score - d.close_total
    N = tot("novel"); sig = {"spread: rotation intact": (dif("contin"), ys), "spread: fresh absences": (-dif("novel"), ys), "spread: tired players": (-dif("load"), ys),
                             "spread: 3-point luck": (-(dif("off3") - dif("def3")), ys), "total: fresh absences": (-(N - N[tune].median()), yt), "total: 3-point luck": (-(tot("off3") + tot("def3")), yt)}
    m, t = d.pred_margin + d.close_spread, d.pred_total - d.close_total
    print(len(d), "games. Before: model 3+ points off the close")
    for n, v, y in (("model spread", m, ys), ("model total", t, yt)):
        s = np.where(v.abs() >= 3, np.sign(v), 0); show(n, d.assign(ask=.505, won=(np.sign(y) * s + 1) / 2)[(s != 0) & (y != 0)])
    print("Indicators")
    for n, (v, y) in sig.items():
        s = strongest(v, tune); show(n, d.assign(ask=.505, won=(np.sign(y) * s + 1) / 2)[(s != 0) & (y != 0)])
        ok = v.notna() & y.notna(); print(f"{'':24s} corr with miss of the close {np.corrcoef(v[ok], y[ok])[0, 1]:+.3f}, t {np.corrcoef(v[ok], y[ok])[0, 1] * ok.sum() ** .5:+.1f}")


def markets(g2, Q):
    u = us().merge(g2[g2.season == 2027].drop(columns="neutral"), on="day"); u = u[((u.home == u.t1) & (u.away == u.t2)) | ((u.home == u.t2) & (u.away == u.t1))].copy()
    u["held"] = u.day >= SPLIT; side = np.where(u.home == u.t1, 1, -1)
    print(u.event.nunique(), "games matched on Polymarket US")
    def bets(x, s): s = np.asarray(s); x = x.assign(ask=np.where(s > 0, x.a, x.s), won=np.where(s > 0, x.won, 1 - x.won)); return x[s != 0]
    f = u[u.type == "team_first_half_spread"]; sd = side[u.type == "team_first_half_spread"]
    show("1st half: rotation intact", bets(f, strongest((f.h_contin - f.a_contin) * sd, ~f.held))); show("1st half: tired players", bets(f, strongest((f.a_load - f.h_load) * sd, ~f.held)))
    f = u[u.type == "team_total_points"].copy(); hm = [w.split()[-1] == (a if h == t1 else c).split()[-1] for w, a, c, h, t1 in zip(f.who, f.team1, f.team2, f.home, f.t1)]
    show("team total: 3-pt luck", bets(f, strongest(-pd.Series(np.where(hm, f.h_off3 + f.a_def3, f.a_off3 + f.h_def3), f.index), ~f.held)))
    q = u[u.type.isin(STAT)].merge(Q, left_on=["game_id", "who"], right_on=["game_id", "name"]); print(len(q), "props matched of", u.type.isin(STAT).sum())
    from math import erf
    cdf = np.vectorize(lambda z: .5 + .5 * erf(z / 2 ** .5)); q["blow"] = cdf((-15 - q.close_spread) / 13.8) + 1 - cdf((15 - q.close_spread) / 13.8)
    q["tax"] = (q.blow * q.tax).where(q.m20 >= 28, 0.); cut = q.tax[~q.held & (q.m20 >= 28)].quantile(.8)
    ix = {k: [P.STATS.index(c) for c in v] for k, v in STAT.items()}
    def share(r):
        l = [(m, v) for m, v in r.log if m >= 8]
        if len(l) < 20: return np.nan
        m10 = np.mean([m for m, _ in l[-10:]]); mid = (r.a + 1 - r.s) / 2
        return (sum(v[ix[r.type]].sum() * min(m10 / m, 1.5) >= r.line for m, v in l) + 10 * mid) / (len(l) + 10)
    q["p"] = [share(r) for r in q.itertuples()]
    show("prop: every under", bets(q, -np.ones(len(q))), .02)
    show("prop: back from absence", bets(q, -q.back.astype(int)), .02); show("prop: new role", bets(q, np.where(q.jump.abs() >= 4, np.sign(q.jump), 0)), .02)
    show("prop: blowout minutes", bets(q, -(q.tax >= cut).astype(int)), .02); show("prop: share over line", bets(q, np.where(q.p - q.a >= .07, 1, np.where(1 - q.p - q.s >= .07, -1, 0))), .02)


if __name__ == "__main__":
    main(*sys.argv[1:])
