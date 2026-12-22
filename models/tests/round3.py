"""Round 3 of the overnight indicator search (Dec 22, 2026): four ideas left after two subagents argued for ten and a third cut six.
Set before looking at results: fair value must beat ask plus fee by 3c, one hour before the game, no other setting tried. Pass = 100+ bets, +2% ROI or better in both
parts (NFL weeks 1-8 / 9-15, CBB Nov / Dec), t by game 2.8 or better (19 tests tonight), and still positive paying 2c more. NFL week 16 on is left out.
Shown prices can be tiny orders, so a pass would still need real books. Usage: python models/tests/round3.py [nfl|cbb]"""
import glob, os, sys
import numpy as np, pandas as pd
sys.path[:0] = ["models/nba/tests", "models/cbb"]
from nba_indicators import FEE, roi
import pm_cbb


def show(name, d):
    """d: game, late (bool), ask and won, both 0-1."""
    d = d.assign(roi=roi(d.ask, d.won), c=100 * (d.won - d.ask - FEE * d.ask * (1 - d.ask)))
    k = d.groupby("game").roi.agg(["sum", "size"]); e = k["sum"] - k["size"] * d.roi.mean(); t = d.roi.sum() / np.sqrt((e ** 2).sum())
    a, b = d[~d.late].roi, d[d.late].roi; worse = roi((d.ask + .02).clip(upper=.995), d.won).mean()
    ok = min(len(a), len(b)) >= 100 and min(a.mean(), b.mean()) >= .02 and t >= 2.8 and worse > 0
    print(f"{name:34s} first {a.mean():+.1%} ({len(a)}) | later {b.mean():+.1%} ({len(b)}) | all {d.roi.mean():+.1%} {d.c.mean():+.1f}c t {t:+.1f} | {d.game.nunique()} games | 2c worse {worse:+.1%}" + ("  PASS" if ok else ""))


def edges(x):
    """Both sides of each market whose fair value p beats the ask plus fee by 3c."""
    s = pd.concat([x.assign(ask=x.l_1 / 100, side="yes"), x.assign(ask=x.s_1 / 100, won=1 - x.won, p=1 - x.p, side="no")])
    return s[s.ask.between(.01, .97) & (s.p - s.ask - FEE * s.ask * (1 - s.ask) >= .03)]


def nfl():
    u = pd.concat([pd.read_csv(f, usecols=["slug", "type", "title", "line", "won", "l_1", "s_1"]).assign(game=os.path.basename(f)[:-7]) for f in glob.glob("data/nfl/us_prices/2026_*.csv.gz")], ignore_index=True)
    wk = u.game.str.split("_").str[1].astype(int); u = u[(wk <= 15) & u.won.isin([0, 1])].assign(late=wk > 8).dropna(subset=["l_1", "s_1"]); u["mid"] = (u.l_1 + 100 - u.s_1) / 200
    td = u[(u.type == "player_touchdowns") & (u.line == 1)].assign(name=lambda d: d.title.str.replace(r" 1\+ touchdowns", "", regex=True), lam=lambda d: -np.log(1 - d.mid.clip(.001, .99)))
    td["share"] = td.lam / td.groupby("game").lam.transform("sum") * .95   # 5% for defense, special teams and players not listed
    f = u[u.type == "player_first_touchdown"].assign(name=lambda d: d.title.str.replace(" scores the first touchdown", ""))
    f = edges(f.merge(td[["game", "name", "share"]], on=["game", "name"]).assign(p=lambda d: d.share)); show("NFL first TD vs anytime TD", f)
    h = pd.read_csv("data/nfl/half_scores.csv.gz").merge(pd.read_csv("data/nfl/games.csv.gz")[["game_id", "spread_line", "total_line", "home_score", "away_score"]], on="game_id").dropna()
    past = h[h.season.between(2010, 2025)]; sg = lambda v: np.where(v > 0, "home", np.where(v < 0, "away", "tie"))
    past = past.assign(half=sg(past.home_h1 - past.away_h1), full=sg(past.home_score - past.away_score), m=past.home_score - past.away_score)
    line = h[h.season == 2026].set_index("game_id")
    def fair(r):
        q = past[((past.spread_line - line.spread_line[r.game]).abs() <= 2) & ((past.total_line - line.total_line[r.game]).abs() <= 3)]
        if len(q) < 100: return np.nan
        if r.type == "game_double_result": a, b = r.slug.split("-htft-")[1].split("-"); return ((q.half == a) & (q.full == b)).mean()
        k = r.slug.split("-margin-")[1]
        if k == "tie": return (q.m == 0).mean()
        m = q.m * (-1 if k.startswith("long") else 1); lo, hi = k.split("-", 1)[1].replace("plus", "99").split("-"); return m.between(int(lo), int(hi)).mean()
    for t, n in (("game_double_result", "NFL half / full result"), ("game_exact_margin", "NFL winning margin band")):
        x = u[(u.type == t) & u.game.isin(line.index)]; x = x.assign(p=[fair(r) for r in x.itertuples()]).dropna(subset=["p"])
        print(f"  {n}: fair {x.p.mean():.3f}, won {x.won.mean():.3f}, {len(x)} markets"); e = edges(x); show(n, e)
        for k, z in (("tight book (1-2c between sides)", e[e.l_1 + e.s_1 <= 102]), ("wide book", e[e.l_1 + e.s_1 > 102])):   # looked at after the result
            print(f"    {k}: {len(z)} bets, {100 * (z.won - z.ask - FEE * z.ask * (1 - z.ask)).mean():+.1f}c, ask {z.ask.mean():.2f}, fair {z.p.mean():.2f}, won {z.won.mean():.2f}")


def cbb():
    b = pd.concat(pd.read_csv(f"data/cbb/box_{y}.csv.gz", low_memory=False) for y in (2026, 2027)); g = pd.read_csv("data/cbb/espn_games_2027.csv.gz")
    b = b[b.event_id.isin(g.event_id)].merge(g[["event_id", "date"]].drop_duplicates("event_id"), on="event_id"); b["min"] = pd.to_numeric(b.MIN, errors="coerce").fillna(0)
    n = b[["team_id", "event_id", "date"]].drop_duplicates().sort_values("date"); n["k"] = n.groupby("team_id").cumcount()
    p = b[b["min"] > 0].merge(n[["team_id", "event_id", "k"]], on=["team_id", "event_id"]).sort_values("date"); q = p.groupby(["team_id", "athlete_id"])
    p["gap"] = p.k - q.k.shift() - 1; p["usual"] = q["min"].transform(lambda v: v.shift().rolling(5, min_periods=2).mean())
    back = set(map(tuple, p.loc[(p.gap >= 2) & (p.usual >= 24), ["event_id", "team_id"]].astype(int).values)); print(" ", len(back), "team games with a starter back")
    d = pd.concat([pd.read_csv(f) for f in glob.glob("data/cbb/us_prices/*.csv.gz")]); s = g.assign(event_id=g.event_id.astype(str), home_name=g.home, away_name=g.away)
    ev = pm_cbb.match(d[["event", "tip", "team1", "team2"]].drop_duplicates("event").rename(columns={"team1": "team", "team2": "other"}), s).dropna(subset=["event_id"])
    ev = ev.assign(event_id=ev.event_id.astype(int), th=ev.team_is_home.astype(bool))[["event", "event_id", "th"]].merge(g[["event_id", "home_id", "away_id", "home_score", "away_score"]].drop_duplicates("event_id"), on="event_id")
    m = np.where(ev.th, 1, -1) * (ev.home_score - ev.away_score); full = d[d.type == "full_game_spread"].merge(ev.assign(m=m)[["event", "m"]], on="event")
    print(f"  check: first side wins when team1 covers the line {((full.m + full.line > 0) == (full.won == 1)).mean():.3f}")
    h, a = [np.array([(e, t) in back for e, t in zip(ev.event_id, ev[c])]) for c in ("home_id", "away_id")]
    ev["fade"] = np.where(h == a, 0, np.where(h == ev.th, 1, 2))   # which side has the returning starter: 1 = team1
    x = d[(d.type == "first_half_spread") & d.l_1.between(25, 75) & d.s_1.between(25, 75) & (d.l_1 + d.s_1 < 112)].merge(ev[ev.fade > 0], on="event")
    x = x.assign(off=(x.l_1 - x.s_1).abs()).sort_values("off").drop_duplicates("event"); t1 = x.fade == 1
    show("CBB 1st half vs returning starter", x.assign(ask=np.where(t1, x.s_1, x.l_1) / 100, won=np.where(t1, 1 - x.won, x.won), game=x.event, late=x.event.str[-10:] >= "2026-12-01"))


if __name__ == "__main__":
    for f in sys.argv[1:] or ["nfl", "cbb"]: globals()[f]()
