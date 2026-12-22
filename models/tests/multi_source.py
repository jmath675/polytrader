"""Learn from other sources, bet only at Polymarket US prices. 2026 seasons; same pass bar and helpers as book_weights.py.
  intl  CBB: buy on Polymarket US when it is off the international Polymarket price at the same minute (spreads and moneylines)
  nfl   NFL games before week 16 (later weeks are held back): Polymarket US number + our model (trained on 1999+ results and closing
        lines), weights relearned weekly; at kickoff also the sportsbook close
Usage: python models/tests/multi_source.py"""
import sys
import numpy as np, pandas as pd
sys.path[:0] = ["models/nfl/tests", "models/cbb/tests", "models/cbb", "models/nfl"]
import cbb_us as C, book_weights as W, pm_cbb
FEE = C.FEE


def intl():
    d = C.load("data/cbb/preds_v3_2027.csv.gz")
    w = pd.concat([pd.read_csv(f) for f in sorted(C.glob.glob("data/cbb/us_prices/*.csv.gz"))])
    g = pd.read_csv("data/cbb/espn_games_2027.csv.gz", dtype={"event_id": str})
    ev = w.drop_duplicates("event")[["event", "tip", "team1", "team2"]].rename(columns={"team1": "team", "team2": "other"})
    ev = pm_cbb.match(ev, g.assign(home_name=g.home, away_name=g.away)).dropna(subset=["event_id"]).set_index("event")
    m = pd.read_csv("data/cbb/pm_markets_2027.csv", dtype={"token": str, "event_id": str}).dropna(subset=["event_id"])
    m["event_id"] = m.event_id.str.replace(".0", "", regex=False)
    p = pd.read_csv("data/cbb/pm_prices_2027.csv.gz", dtype={"token": str}).sort_values("t")
    S = pd.read_csv("data/cbb/pm_center_spreads_2027.csv.gz", dtype={"event_id": str})
    rows = []
    for h in (24, 12, 6, 3, 1, 0.5):
        key = m.assign(t=pd.to_datetime(m.tip, utc=True).map(lambda x: int(x.timestamp())) - int(h * 3600)).sort_values("t")
        q = pd.merge_asof(key, p, on="t", by="token", tolerance=2 * 3600).dropna(subset=["p"])
        # pm_markets keeps each game's most-traded spread, in-game trading included, which leaks the final score. So spreads come from
        # pm_center_spreads: the line closest to Polymarket US's own number 12h before tip.
        q = pd.concat([q[q.kind == "moneyline"], S.assign(kind="spreads", p=S[f"p_{h}"]).dropna(subset=["p"])])
        q = q[q.p.between(.1, .9)]
        q["num"] = -q.line + C.SD["full_game_spread"] * C.inv(q.p)      # margin for `team` that the price implies
        for kind in ("spreads", "moneyline"):
            z = q[q.kind == kind].drop_duplicates("event_id").set_index("event_id")
            if kind == "spreads":
                x = C.main_lines(d[d.type == "full_game_spread"], h)
            else:
                x = w[w.type == "full_game_winner"].dropna(subset=[f"l_{h}", f"s_{h}"]).assign(l=lambda v: v[f"l_{h}"], s=lambda v: v[f"s_{h}"])
                x = x[(x.l + x.s - 100).between(0, 15) & x.l.between(5, 95)]
            x = x.assign(id=x.event.map(ev.event_id), th=x.event.map(ev.team_is_home)).dropna(subset=["id"]).reset_index(drop=True)
            same = x.id.map(z.team_is_home.astype(str)) == x.th.astype(str)
            if kind == "spreads":
                f = np.where(same, 1, -1) * x.id.map(z.num); k = f.notna(); b = W.bets(x[k], f[k])
            else:
                f = x.id.map(z.p); f = f.where(same, 1 - f); k = f.notna(); x, f = x[k], 100 * f[k]
                fee = lambda c: FEE * c * (100 - c) / 100
                el, es = f - x.l - fee(x.l), 100 - f - x.s - fee(x.s); up = el >= es
                b = x.assign(ev=np.where(up, el, es), pnl=np.where(up, 100 * x.won - x.l - fee(x.l), 100 * (1 - x.won) - x.s - fee(x.s)))
                b = b[b.ev >= C.EDGE]
            rows.append(W.line(f"intl {kind}", h, b.assign(moved=np.nan), int(k.sum())))
    return rows


def nfl():
    import nfl_thin as T
    N = T.N
    d = T.load(); g = N.load_games()
    x = g[g.season >= 2023].copy(); x["mph"] = np.where(x.indoor == 1, 0, N.CALM)
    qb = pd.read_csv(N.QB_HIST)
    lg = pd.concat([x.assign(team=x[s + "_team"], qb=x[s + "_qb_id"], side=s) for s in ("home", "away")]).sort_values(["gameday", "game_id"])
    lg["last"] = lg.groupby("team").qb.shift().fillna(lg.qb)            # last game's starter: known days ahead
    for s in ("home", "away"):
        x[f"{s}_qb_exp"] = x.game_id.map(lg[lg.side == s].set_index("game_id")["last"])
    x["home_qbv"], x["away_qbv"] = N.qb_values(x.assign(home_qb=x.home_qb_id, away_qb=x.away_qb_id), qb, x)
    x["home_qbx"], x["away_qbx"] = N.qb_values(x.assign(home_qb=x.home_qb_exp, away_qb=x.away_qb_exp), qb, x)
    w = N.walk(x, 2026); w = w[w.week <= 15].set_index("game_id")
    C.SD = {"full_game_spread": T.SD_M, "full_game_total": T.SD_T}
    d = d[d.type.isin(["team_full_game_spread", "team_full_game_total", "game_full_game_total", "team_points_full_game_total"]) & d.game_id.isin(w.index)]
    d = d[~d.type.str.startswith("team_points")]
    d = d.assign(type=d.type.str.replace("^(team|game)_", "", regex=True), event=d.game_id, side=0, tip=d.game_id.map(w.gameday.dt.strftime("%Y-%m-%d")))
    W.START, rows = "2026-10-05", []
    for h in (120, 72, 24, 6, 0):
        z = C.main_lines(d, h)
        sp = z.type == "full_game_spread"                              # Polymarket US lists the away team first
        z["model"] = np.where(sp, -z.event.map(w.margin), z.event.map(w.points))
        z["close"] = np.where(sp, -z.event.map(w.spread_line), z.event.map(w.total_line))
        z["res"] = np.where(sp, -z.event.map(w.result), z.event.map(w.total))
        cols = ["model"] + (["close"] if h == 0 else [])
        for kind in W.KINDS:
            y = z[z.type == kind].dropna(subset=cols).reset_index(drop=True); test = y[y.tip >= W.START]
            learned, wt = W.walk(y, cols)
            for name, f in {**{c: y[c] for c in cols}, "learned": learned}.items():
                rows.append(W.line(f"nfl {kind[10:]} {name}", h, W.bets(test, f[test.index]).assign(moved=np.nan), len(test)))
            print("nfl weights", kind[10:], h, {k: float(v) for k, v in wt.items()}, "miss: Polymarket", round((y.res - y.mkt).abs().mean(), 2), "model", round((y.res - y.model).abs().mean(), 2))
    return rows


if __name__ == "__main__":
    r = intl() + nfl()
    print(pd.DataFrame(r).drop(columns="moved").to_string(index=False))
