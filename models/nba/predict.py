"""Expected NBA spread and total from the players available -> state/nba_preds.csv. Reference only, no bets.
Each player has a rating: recent box-score rates per minute, pulled toward a bench player's when they have few minutes. A team's number is
rating x expected minutes over the players available, shared out to 240 minutes, so a star sitting out moves it. Past games set the weight of
each stat. Added on top: team results ratings, back-to-backs, home court, and how far past closing lines sat from the model for each team.
Backtest (python models/nba/predict.py test): seasons 2024-25 on, using who was available at tip-off."""
import json, os, re, sys
import numpy as np, pandas as pd, requests
sys.path.insert(0, "models/cbb")
import ratings as R

D, SD = "data/nba", 13.8
STATS = ["points", "field_goals_made", "field_goals_attempted", "three_point_field_goals_made", "three_point_field_goals_attempted", "free_throws_made", "free_throws_attempted",
         "offensive_rebounds", "defensive_rebounds", "assists", "steals", "blocks", "turnovers", "fouls", "plus_minus"]
N = len(STATS)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/"


def load():
    g = pd.read_csv(f"{D}/games.csv.gz")
    g = g[g.status.isin(["STATUS_FINAL", "STATUS_SCHEDULED"]) & (g.season_type != 1) & (g.home_id <= 30) & (g.away_id <= 30)].copy()
    g["date"] = pd.to_datetime(g.tip, utc=True); g["day"] = (g.date - pd.Timedelta(hours=10)).dt.tz_localize(None).dt.floor("D")
    g["neutral"] = g.neutral.astype(bool); g["final"] = g.status == "STATUS_FINAL"
    b = pd.concat(pd.read_csv(f"{D}/{f}", low_memory=False) for f in sorted(os.listdir(D)) if f.startswith("box_"))
    b[STATS + ["minutes"]] = b[STATS + ["minutes"]].apply(pd.to_numeric, errors="coerce").fillna(0)
    b["play"] = ((b.minutes > 0) | b.reason.fillna("").str.upper().str.startswith("COACH")).astype(float)   # on the bench by choice = available
    L = pd.concat(pd.read_csv(f"{D}/{f}") for f in sorted(os.listdir(D)) if re.fullmatch(r"lines_\d{4}\.csv\.gz", f))   # not lines_all or lines_espn_*, which name their columns differently
    L = L.dropna(subset=["close_spread"]).drop_duplicates("event_id").rename(columns={"event_id": "game_id"})
    return g.sort_values(["date", "game_id"]).reset_index(drop=True), b[b.game_id.isin(g.game_id)], L[["game_id", "open_spread", "close_spread", "open_total", "close_total"]]


def expected_minutes(recent, chance=1.0):
    """Recent average minutes of the available players, scaled to 240 a team with nobody above 39."""
    m = np.asarray(recent, float) * chance
    for _ in range(4): m = np.minimum(m * 240 / m.sum(), 39)
    return m


def lineups(g, b, K=400, half=60, half_min=6, carry=.75):
    """Per game: each side's summed player stats per 48 minutes and how that differs from its usual lineup, using earlier games only."""
    A, M, P, C, T = b[STATS].values.astype(float), b.minutes.values, b.athlete_id.values, b.play.values, b.team_id.values
    rows = b.reset_index(drop=True).groupby("game_id").indices
    bench = .9 * A.sum(0) / M.sum(); bench[-1] = -.045
    dec, dec_min, st, usual, out = .5 ** (1 / half), .5 ** (1 / half_min), {}, {}, []
    for r in g.itertuples():
        ii, row = rows.get(r.game_id, []), []
        for t in (r.home_id, r.away_id):
            rate, mins, ch = [bench], [1.], [1.]
            for i in ii:
                if T[i] != t or C[i] == 0: continue
                s = st.get(P[i]); ch.append(C[i])
                if s is None: rate.append(bench); mins.append(4.); continue
                c = carry if s[4] != r.season else 1
                rate.append((s[0] * c + K * bench) / (s[1] * c + K)); mins.append(max(s[2] / s[3], 1.))
            v = expected_minutes(mins, np.array(ch)) @ np.array(rate) / 5
            u = usual.get(t, (v, 1.)); row += [*v, *(v - u[0] / u[1])]
            if r.final: usual[t] = (u[0] * .93 + v, u[1] * .93 + 1)
        out.append(row)
        if not r.final: continue
        for i in ii:
            if C[i] == 0: continue
            s = st.setdefault(P[i], [np.zeros(N), 0., 0., 0., r.season])
            if s[4] != r.season: s[:] = [s[0] * carry, s[1] * carry, s[2] * .5, s[3] * .5, r.season]
            s[:] = [s[0] * dec + A[i], s[1] * dec + M[i], s[2] * dec_min + M[i], s[3] * dec_min + 1, s[4]]
    return np.array(out)


def ridge(F, y, season, final, lam=30.):
    """Each season predicted with weights learned from the earlier ones."""
    p = np.full(len(F), np.nan)
    for yr in range(2021, season.max() + 1):
        a, t = (season < yr) & (season >= 2017) & final, season == yr
        mu, sd = F[a].mean(0), F[a].std(0) + 1e-9; Z = (F - mu) / sd
        p[t] = Z[t] @ np.linalg.solve(Z[a].T @ Z[a] + lam * np.eye(F.shape[1]), Z[a].T @ (y[a] - y[a].mean())) + y[a].mean()
    return p


def line_gap(p, close, g, sign, dec=.9, k=3):
    """How far past closing lines sat from the model for these two teams (sign -1 = spread, +1 = total)."""
    st, out = {}, np.zeros(len(p))
    for i, (h, a, s) in enumerate(zip(g.home_id, g.away_id, g.season)):
        f = [(x[0] / (x[1] + k) * (1 if x[2] == s else .5)) if (x := st.get(t)) else 0. for t in (h, a)]
        out[i] = f[0] + sign * f[1]
        if np.isnan(close[i] - p[i]): continue
        e = close[i] - p[i] - out[i]
        for t, sg, cur in ((h, 1, f[0]), (a, sign, f[1])):
            x = st.get(t)
            if x is None or x[2] != s: x = [cur * k / 2, k / 2, s] if x else [0., 0., s]
            st[t] = [x[0] * dec + cur + sg * e / 2, x[1] * dec + 1, s]
    return out


def model(g, b, L):
    """g with pred_margin and pred_total. Scheduled games need their available players in b."""
    X = lineups(g, b); H, HU, A, AU = np.split(X, 4, axis=1)
    prior, team = {}, []
    for y, x in g.groupby("season"):
        res, prior = R.run(y, prior, carry=.6, step=1, g=x, train=x[x.final], lam=4., half_life=60.); team.append(res)
    team = pd.concat(team).set_index("game_id").loc[g.game_id]
    last, rest = {}, []
    for r in g.itertuples():
        rest.append([(r.day - last.get(t, r.day - pd.Timedelta(days=9))).days == 1 for t in (r.home_id, r.away_id)]); last[r.home_id] = last[r.away_id] = r.day
    rest, s, f = np.array(rest, float), g.season.values, g.final.values
    close = g[["game_id"]].merge(L, on="game_id", how="left")
    m = ridge(np.c_[team.pred_margin, H - A, HU - AU, ~g.neutral, rest], (g.home_score - g.away_score).values.astype(float), s, f)
    t = ridge(np.c_[team.pred_total, H + A, HU + AU, rest.sum(1), g.season_type == 3], (g.home_score + g.away_score).values.astype(float), s, f)
    return g.assign(pred_margin=m + line_gap(m, -close.close_spread.values, g, -1), pred_total=t + line_gap(t, close.close_total.values, g, 1))


def tonight(up, g, b):
    """Rows for b: each team's players from its last 10 games, minus those ESPN lists as out; day-to-day counts half."""
    st = {}
    for x in (i for t in requests.get(ESPN + "injuries", timeout=30).json()["injuries"] for i in t["injuries"]):
        m = re.search(r"/id/(\d+)", json.dumps(x["athlete"].get("links") or ""))
        if m: st[int(m[1])] = 0. if x["status"].lower() != "day-to-day" else .5
    f = g[g.final & (g.season == up.season.max())]; latest = b.merge(f[["game_id", "date"]], on="game_id").sort_values("date").drop_duplicates("athlete_id", keep="last")
    out = []
    for r in up.itertuples():
        for t in (r.home_id, r.away_id):
            last10 = f[(f.home_id == t) | (f.away_id == t)].date.iloc[-10:].min()
            q = latest[(latest.team_id == t) & (latest.date >= last10)]
            out.append(pd.DataFrame({"game_id": r.game_id, "team_id": t, "athlete_id": q.athlete_id, "name": q.athlete_display_name, "play": q.athlete_id.map(st).fillna(1.), **dict.fromkeys(STATS + ["minutes"], 0.)}))
    return pd.concat(out)


def book(days):
    """{game_id: (home spread, total)} listed on ESPN now."""
    out = {}
    for day in days:
        for e in requests.get(ESPN + "scoreboard", params={"dates": f"{day:%Y%m%d}"}, timeout=30).json().get("events") or []:
            o = (e["competitions"][0].get("odds") or [None])[0] or {}
            out[int(e["id"])] = (o.get("spread"), o.get("overUnder"))
    return out


def test():
    g, b, L = load(); g = g[g.final].reset_index(drop=True)
    d = model(g, b, L).merge(L, on="game_id"); d = d[(d.season >= 2025) & (d.season_type == 2)]
    m, t = d.home_score - d.away_score, d.home_score + d.away_score
    for k, y, p, o, c in (("spread", m, d.pred_margin, -d.open_spread, -d.close_spread), ("total", t, d.pred_total, d.open_total, d.close_total)):
        w = (np.sign(p - c) == np.sign(y - c))[((p - c).abs() >= 3) & (y != c)]
        print(f"{k}: {len(d)} games, miss {(y - p).abs().mean():.2f} (open {(y - o).abs().mean():.2f}, close {(y - c).abs().mean():.2f}); 3+ points off the close wins {w.mean():.1%} of {len(w)}")


def main(days=2):
    g, b, L = load(); now = pd.Timestamp.now(tz="UTC")
    up = g[~g.final & g.date.between(now, now + pd.Timedelta(days=days))]
    if up.empty: print("no games"); return
    g = g[g.final | g.game_id.isin(up.game_id)].reset_index(drop=True); on = tonight(up, g, b)
    d = model(g, pd.concat([b, on]), L); d = d[~d.final].copy()
    away = on[on.play < 1].groupby(["game_id", "team_id"]).apply(lambda x: ", ".join(n + ("" if p == 0 else " (maybe)") for n, p in zip(x["name"], x.play)), include_groups=False).to_dict()
    for side in ("home", "away"): d[f"{side}_out"] = [away.get((i, t), "") for i, t in zip(d.game_id, d[f"{side}_id"])]
    d["pred_margin"], d["pred_total"] = d.pred_margin.round(1), d.pred_total.round(1)
    d["p_home_win"] = [round(phi(m / SD), 3) for m in d.pred_margin]
    o = book(pd.DatetimeIndex(d.day.unique()))
    d["book_spread"], d["book_total"] = [o.get(i, (None, None))[0] for i in d.game_id], [o.get(i, (None, None))[1] for i in d.game_id]
    d[["tip", "game_id", "home", "away", "pred_margin", "pred_total", "p_home_win", "book_spread", "book_total", "home_out", "away_out"]].to_csv("state/nba_preds.csv", index=False)
    print(len(d), "games -> state/nba_preds.csv")


def phi(x):
    from math import erf
    return .5 + .5 * erf(x / 2 ** .5)


if __name__ == "__main__":
    test() if sys.argv[1:] == ["test"] else main()
