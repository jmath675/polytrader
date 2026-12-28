"""Every model's bets at real Polymarket US prices, API fee included: the only place we can trade. Sportsbook seasons are for learning only.
One rule for all, set before any result was seen: the buy prices of the two sides add up to 100-106c, each is 5-95c, our chance is within 15c of
the price, and expected profit after the fee is 3c+. One bet per game, market and hour: the best one. Four hours are scored and none was
picked as the main one beforehand, so the best hour is partly luck. Displayed prices; how many shares were for sale is unknown.
Our chance = the market's own price moved by the model's correction, learned on earlier seasons only at sportsbook openers.
Usage: python models/polymarket.py nhl|cbb        (tennis: models/tennis/model.py)"""
import glob, os, sys
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
from statistics import NormalDist
import numpy as np, pandas as pd
sys.path[:0] = ["models/nhl", "models/cbb"]
FEE, WIDTH, MIN_EV, FAR, LOW = .0695, 6, 3.0, 15, 5
inv, cdf = (np.vectorize(f, otypes=[float]) for f in (lambda p: NormalDist().inv_cdf(min(max(p, .005), .995)) if p == p else np.nan, NormalDist().cdf))
fee = lambda c: FEE * c * (100 - c) / 100


def quotes(d, h):
    """Usable markets h hours before the game: l and s = cents to buy each side, mid = the market's chance for the first side."""
    x = d.assign(l=d[f"l_{h}"], s=d[f"s_{h}"]); x = x[(x.l + x.s - 100).between(0, WIDTH) & x.l.between(LOW, 100 - LOW) & x.s.between(LOW, 100 - LOW) & x.won.isin([0, 1])]
    return x.assign(mid=(x.l + 100 - x.s) / 200)


def bets(x):
    """x needs p, our chance for the first side."""
    el, es = 100 * x.p - x.l - fee(x.l), 100 * (1 - x.p) - x.s - fee(x.s); long = el >= es
    x = x.assign(long=long, ev=np.maximum(el, es), cost=np.where(long, x.l + fee(x.l), x.s + fee(x.s)), pay=np.where(long, x.won, 1 - x.won) * 100.0)
    x = x[x.p.notna() & (abs(x.p - x.mid) * 100 <= FAR) & (x.ev >= MIN_EV)]; return x.sort_values("ev", ascending=False).drop_duplicates(["event", "type"])


def show(z):
    if len(z) < 2: return f"{len(z)} bets"
    r = z.pay - z.cost; return f"{len(z)} bets, right {(z.pay > 50).mean() * 100:.1f}%, paid {z.cost.mean():.1f}c, ROI {r.sum() / z.cost.sum() * 100:+.1f}% +- {r.std() / len(z) ** .5 / z.cost.mean() * 100:.1f}"


def center(x, sd):
    """Each game's own number (margin for the first team, or total) from the market nearest 50c."""
    c = x.loc[(x.mid - .5).abs().groupby(x.event).idxmin()]; return (np.where(c.type == "total", c.line.fillna(0), -c.line.fillna(0)) + sd * inv(c.mid), c.event)


# ---- NHL
MASCOT = dict(zip("Avalanche,Blackhawks,Blue Jackets,Blues,Bruins,Canadiens,Canucks,Capitals,Devils,Ducks,Flames,Flyers,Golden Knights,Hurricanes,Islanders,Jets,Kings,Kraken,Lightning,Mammoth,Maple Leafs,Oilers,Panthers,Penguins,Predators,Rangers,Red Wings,Sabres,Senators,Sharks,Stars,Wild".split(","),
                  "COL,CHI,CBJ,STL,BOS,MTL,VAN,WSH,NJD,ANA,CGY,PHI,VGK,CAR,NYI,WPG,LAK,SEA,TBL,ARI,TOR,EDM,FLA,PIT,NSH,NYR,DET,BUF,OTT,SJS,DAL,MIN".split(",")))
def nhl(hours):
    import model as M
    np.seterr(all="ignore"); d = M.table(range(2009, 2028)); u = pd.read_csv("data/nhl/us_prices.csv.gz"); u["a"], u["b"] = u.team1.map(MASCOT), u.team2.map(MASCOT); u["day"] = (pd.to_datetime(u.tip, utc=True) - pd.Timedelta(hours=10)).dt.tz_localize(None).dt.normalize()
    g = d[d.season >= 2026].reset_index(drop=True); g["i"] = g.index; side = lambda h, a, v: g[["day", "i", h, a]].rename(columns={h: "a", a: "b"}).assign(home1=v)
    u = u.merge(pd.concat([side("home", "away", True), side("away", "home", False)]), on=["day", "a", "b"]); sg = np.where(u.home1, 1, -1); real = sg * u.i.map(g.real_m)
    ok = np.select([u.type == "winner", u.type == "spread"], [real > 0, real + u.line > 0], u.i.map(g.real_t) > u.line) == (u.won == 1); print("NHL games", u.event.nunique(), u.groupby(u.i.map(g.season)).event.nunique().to_dict(), "settle as our scores say:", round(ok[u.won.isin([0, 1])].mean(), 4))
    W = {s: M.learn(d[(d.season < s) & d.close_m.notna()]) for s in (2026, 2027)}; out = {}
    for h in hours:
        x = quotes(u, h); o = []
        for b, kinds in (("m", ["winner"]), ("p", ["spread"]), ("t", ["total"])):
            y = x[x.type.isin(kinds)]; c, ev = center(x[x.type == ("total" if b == "t" else "winner")], M.SD_T if b == "t" else M.SD_M); num = pd.Series(c, ev.to_numpy()); y = y[y.event.isin(num.index)]
            if b == "p": y = y[y.line.abs() == 1.5]
            q = g.loc[y.i].reset_index(drop=True); flip = np.where(y.home1, 1, -1) if b != "t" else 1; v = flip * num.reindex(y.event).to_numpy(); at = "close" if b == "p" else "open"; q[f"{at}_{M.axis(b)}"] = v; z = np.full(len(q), np.nan)
            for s in W: k = (q.season == s).to_numpy(); w = np.array(W[s][f"{b}_{at}"]); z[k] = M.inputs(q[k], W[s], b, at) @ w[:-1] + w[-1]
            f = y.mid.to_numpy(); o.append(y.assign(p=1 / (1 + np.exp(-np.log(f / (1 - f)) - flip * z)), season=q.season.to_numpy(), part=M.part(g)[y.i]))
        out[h] = bets(pd.concat(o))
    return out


# ---- college basketball
SD = {"m": 11.2, "t": 16.6}
def cbb(hours):
    import v4, pm_cbb
    from concurrent.futures import ProcessPoolExecutor
    d = v4.add_opens(v4.all_features(*v4.setup(seasons=v4.ALL, pre_years=v4.EVEN), seasons=v4.ALL)); u = pd.concat([pd.read_csv("data/cbb/us_prices_2026.csv.gz")] + [pd.read_csv(f) for f in sorted(glob.glob("data/cbb/us_prices/*.csv.gz"))])
    u["type"] = u.type.replace({"full_game_winner": "winner", "full_game_spread": "spread", "full_game_total": "total"}); u = u[u.type.isin(["winner", "spread", "total"])]
    g = pd.concat([pd.read_csv(f"data/cbb/espn_games_{s}.csv.gz", dtype={"event_id": str}) for s in (2026, 2027)]); ev = u[["event", "tip", "team1", "team2"]].drop_duplicates("event").rename(columns={"team1": "team", "team2": "other"}); n = len(ev)
    ev = pm_cbb.match(ev, g.assign(home_name=g.home, away_name=g.away)).dropna(subset=["event_id"]); ev["event_id"] = ev.event_id.astype(int); q = d[d.season >= 2026].drop_duplicates("event_id").set_index("event_id"); ev = ev[ev.event_id.isin(q.index)]
    u = u.merge(ev[["event", "event_id", "team_is_home"]], on="event"); sg = np.where(u.team_is_home.astype(bool), 1, -1); real = sg * u.event_id.map(q.real_m); has = u.won.isin([0, 1]) & real.notna()
    ok = np.select([u.type == "winner", u.type == "spread"], [real > 0, real + u.line > 0], u.event_id.map(q.real_t) > u.line) == (u.won == 1); print("CBB games", u.event.nunique(), "of", n, u.groupby(u.event_id.map(q.season)).event.nunique().to_dict(), "settle as our scores say:", round(ok[has].mean(), 4))
    u = u.assign(sg=sg)[ok | ~has]; W = {}      # a mismatch means the wrong game was matched
    for s in (2026, 2027): t = d[d.season < s]; W[s] = v4.learn(t); W[s].update(v4.learn_sure(t))
    out = {}
    for h in hours:
        x = quotes(u, h); o = []
        for kind, a in (("winner", "m"), ("spread", "m"), ("total", "t")):
            y = x[x.type == kind]; c, e = center(y, SD[a]); y = y[y.event.isin(e)]; num = pd.Series(c, e.to_numpy()).reindex(y.event).to_numpy(); flip = y.sg.to_numpy() if a == "m" else 1
            r = q.loc[y.event_id].reset_index(); r["open_" + a] = flip * num; c = np.full(len(r), np.nan)
            for s in W: k = (r.season == s).to_numpy(); c[k] = v4.chance(r[k], W[s], a)
            o.append(y.assign(p=cdf(inv(y.mid) + flip * inv(c)), sure=np.maximum(c, 1 - c), season=r.season.to_numpy()))
        out[h] = bets(pd.concat(o))
    return out


if __name__ == "__main__":
    for h, z in {"nhl": nhl, "cbb": cbb}[sys.argv[1]](("24", "12", "6", "1")).items():
        for k, q in z.groupby("type"): print(f"{h}h {k}: {show(q)} | " + " | ".join(f"{int(s)}: {show(y)}" for s, y in q.groupby("season")))
        if "sure" in z: print(f"{h}h best picks, 60%+:", " | ".join(f"{k}: {show(q)}" for k, q in z[z.sure >= .6].groupby("type")))
