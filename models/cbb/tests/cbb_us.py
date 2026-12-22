"""Test the CBB model on real Polymarket US prices (data/cbb/us_prices/), 2026-27 season: full game, first half and team totals.
Fair value = the market's own number moved part of the way (k) to a second opinion, then compared with the price to BUY plus the fee.
  model: opinion from the v3 model.   main: opinion from the same game's full-game spread and total at that hour (no model).
k is fit on games before SPLIT as the share of the gap the RESULT closes; bets are scored on games from SPLIT on.
One bet per game, market type and hour: the rung nearest 50c. Prices don't show how many shares were for sale.
Usage: python models/cbb/tests/cbb_us.py [preds.csv]"""
import glob, sys
import numpy as np, pandas as pd
from statistics import NormalDist
sys.path.insert(0, "models/cbb")
import pm_cbb

SPLIT, FEE, EDGE = "2026-12-01", 0.0695, 2.0   # EDGE = cents of expected profit after ask and fee, set before testing
SD = {"full_game_spread": 11.2, "full_game_total": 16.6, "first_half_spread": 8.3, "first_half_total": 11.0, "total_points": 9.9}
HOURS = {"full_game_spread": (24, 18, 12, 6), "full_game_total": (24, 18, 12, 6), "total_points": (18, 12, 6, 2), "first_half_spread": (6, 4, 2, 1), "first_half_total": (6, 4, 2, 1)}
inv, cdf = np.vectorize(NormalDist().inv_cdf), np.vectorize(NormalDist().cdf)


def load(preds):
    d = pd.concat([pd.read_csv(f) for f in sorted(glob.glob("data/cbb/us_prices/*.csv.gz"))])
    g = pd.read_csv("data/cbb/espn_games_2027.csv.gz", dtype={"event_id": str})
    ev = d[["event", "tip", "team1", "team2"]].drop_duplicates("event").rename(columns={"team1": "team", "team2": "other"})
    ev = pm_cbb.match(ev, g.assign(home_name=g.home, away_name=g.away)).dropna(subset=["event_id"])
    p = pd.read_csv(preds, dtype={"event_id": str}).drop_duplicates("event_id").set_index("event_id")
    s = np.where(ev.team_is_home.astype(bool), 1, -1)
    ev["pm"], ev["pt"] = s * ev.event_id.map(p.pred_margin), ev.event_id.map(p.pred_total)
    ev["m"], ev["t"] = s * ev.event_id.map(p.home_score - p.away_score), ev.event_id.map(p.home_score + p.away_score)
    d = d[d.type.isin(SD)].merge(ev[["event", "pm", "pt", "m", "t"]], on="event").dropna(subset=["pm", "m"])
    code = d.slug.str.extract(r"-tt-([a-z0-9]+)-")[0]
    d["side"] = np.where(d.type != "total_points", 0, np.where(code == d.event.str.split("-").str[1], 1, 2))   # team total: which team
    return d


def main_lines(d, h):
    """Each market's own number at hour h (margin for team1, or points), from the rung nearest 50c with a usable book."""
    x = d.assign(l=d[f"l_{h}"], s=d[f"s_{h}"]).dropna(subset=["l", "s"])
    x["mid"] = (x.l + 100 - x.s) / 200
    x = x[(x.l + x.s - 100).between(0, 15) & x.mid.between(.25, .75)]
    x = x.loc[(x.mid - .5).abs().groupby([x.event, x.type, x.side]).idxmin()] if len(x) else x
    sd, spread = x.type.map(SD), x.type.str.endswith("spread")
    x["mkt"] = np.where(spread, -x.line, x.line) + sd * inv(x.mid)
    return x


def opinions(x, r):
    """The two second opinions. r = first-half share of (margin, total), fit on the early games."""
    full = x[x.type.str.startswith("full_game")].pivot(index="event", columns="type", values="mkt").reindex(columns=["full_game_spread", "full_game_total"])
    fm, ft = x.event.map(full.full_game_spread), x.event.map(full.full_game_total)
    def view(m, t):
        return np.select([x.type == "full_game_spread", x.type == "full_game_total", x.type == "first_half_spread", x.type == "first_half_total", x.side == 1],
                         [m, t, r[0] * m, r[1] * t, (t + m) / 2], (t - m) / 2)
    return x.assign(model=view(x.pm, x.pt), main=np.where(x.type.str.startswith("full_game"), np.nan, view(fm, ft)))


def score(x, opinion, k):
    fair = x.mkt + k * (x[opinion] - x.mkt)
    sp = x.type.str.endswith("spread")
    p = cdf(np.where(sp, fair + x.line, fair - x.line) / x.type.map(SD))
    fee = lambda c: FEE * c * (100 - c) / 100
    el, es = 100 * p - x.l - fee(x.l), 100 * (1 - p) - x.s - fee(x.s)
    long = el >= es
    return x.assign(ev=np.where(long, el, es), cost=np.where(long, x.l + fee(x.l), x.s + fee(x.s)), hit=np.where(long, x.won, 1 - x.won))


def result(x):
    """Actual number each full-game or team market settled on (first halves are only known as won / lost)."""
    return np.select([x.type == "full_game_spread", x.type == "full_game_total", x.side == 1, x.side == 2], [x.m, x.t, (x.t + x.m) / 2, (x.t - x.m) / 2], np.nan)


if __name__ == "__main__":
    d = load(sys.argv[1] if len(sys.argv) > 1 else "data/cbb/preds_v3_2027.csv.gz")
    d["early"] = d.tip < SPLIT
    chk = d[d.type == "full_game_spread"]; print(d.event.nunique(), "games; long side settles as expected:", round(((chk.m + chk.line > 0) == (chk.won == 1)).mean(), 4))
    c = main_lines(d[d.early], 0); w = c.pivot_table(index="event", columns=["type", "side"], values="mkt")
    a, b = w[("full_game_spread", 0)], w[("first_half_spread", 0)]; r = ((a * b).sum() / (a[b.notna()] ** 2).sum(), (w[("first_half_total", 0)] / w[("full_game_total", 0)]).mean())
    print("first-half share of margin %.3f, total %.3f" % r)
    close = main_lines(d, 0).set_index(["event", "type", "side"]).mkt
    rows = []
    for kind, hours in HOURS.items():
        for h in hours:
            x = main_lines(d[(d.type == kind) | d.type.str.startswith("full_game")], h)
            x = opinions(x, r)[lambda q: q.type == kind]
            x["move"] = [close.get(i, np.nan) for i in zip(x.event, x.type, x.side)] - x.mkt
            # first halves: a win or loss near 50c is worth sd x sqrt(2 pi) x (won - price) points on average
            x["res"] = result(x)
            x["res"] = x.res.fillna(x.mkt + x.type.map(SD) * 2.507 * (x.won - (x.l + 100 - x.s) / 200))
            for op in ("model", "main"):
                z = x.dropna(subset=[op]); e = z[z.early]
                if len(e) < 50: continue
                gap = e[op] - e.mkt; k = float(np.clip((gap * (e.res - e.mkt)).sum() / (gap ** 2).sum(), 0, 1))
                t = z[~z.early]; s = score(t, op, k); bet = s[s.ev >= EDGE]; pnl = 100 * bet.hit - bet.cost
                rows.append(dict(kind=kind, h=h, op=op, n_fit=len(e), k=round(k, 2), n_test=len(t), book=(t.l + t.s - 100).median(), corr_move=round((t[op] - t.mkt).corr(t.move), 3),
                                 bets=len(bet), cents=round(pnl.mean(), 1), se=round(pnl.std() / max(len(bet), 1) ** .5, 1)))
    print(pd.DataFrame(rows).to_string(index=False))
