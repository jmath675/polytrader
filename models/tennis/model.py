"""Tennis game spreads: the chance a player covers any games handicap, for ATP and WTA main-tour matches.
1. The match-winner price says who is better. table() adds what it misses: Elo by surface, and three habits from each player's past matches:
   winning by more games than the price implied (dom), playing closer or more lopsided matches than expected (tight), and playing long matches (long).
2. cover(): for each handicap, one regression turns those into a chance (LINES, learned on 2010 on).
Polymarket US 1 hour out: 465 bets, +7.5% +- 3.7; bought half an hour later +4.5%, at the start -2.1%; at 3h +0.4%, at 6h -2.7%. Displayed prices, size unknown.
Only earlier days are used. Usage: python models/tennis/model.py -> learn on even years 2010-20, score odd years and 2022-26, then Polymarket US prices."""
import os
os.environ.setdefault("OMP_NUM_THREADS", "1"); os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import sys, unicodedata
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
import numpy as np, pandas as pd
EVEN = range(2010, 2021, 2)
LINES = [-7.5, -6.5, -5.5, -4.5, -3.5, -2.5, -1.5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5]
sig = lambda x: 1 / (1 + np.exp(-x)); lg = lambda p: np.log(p / (1 - p))


def matches():
    """Completed matches with odds: margin and total in games, seen from player 1, and player 1's chance (q, in log odds) from average closing match odds."""
    d = pd.concat([pd.read_csv(f"data/tennis/{t}.csv.gz", low_memory=False).assign(tour=t) for t in ("atp", "wta")], ignore_index=True)
    s = d.Score.fillna("").str.extractall(r"(\d+)-(\d+)").astype(int).groupby(level=0)[[0, 1]].sum(); s = s.reindex(d.index)
    a, b = [next_valid(d, c) for c in ("1", "2")]; hold = 1 / a + 1 / b
    d = d.assign(day=pd.to_datetime(d.Date), margin=s[0] - s[1], total=s[0] + s[1], q=np.where((hold > 1) & (hold < 1.15), lg((1 / a) / hold), np.nan), bo5=(pd.to_numeric(d["Best of"], errors="coerce") == 5) * 1.0, won=(d.Winner == d.Player_1) * 1.0,
                 surf=d.Surface.fillna("Hard").str[0], done=(d.Status == "completed") & s[0].notna() & (s[0] + s[1] >= 12), p1=d.tour + d.Player_1.str.strip(), p2=d.tour + d.Player_2.str.strip())
    return d.sort_values("day", kind="stable").reset_index(drop=True)


def next_valid(d, n):
    """Decimal odds of one player: market average, else Pinnacle, else bet365."""
    out = pd.Series(np.nan, d.index)
    for c in ("Avg_", "Pinnacle_", "B365_"): x = pd.to_numeric(d[c + n], errors="coerce"); out = out.fillna(x.where(x > 1))
    return out


BASE = ["q", "bo5", "wta"]; HABITS = ["elo", "tight"]      # dom and long added nothing on even years
def expected(d):
    """What the match odds alone imply for the margin and for its size: averages by odds, tour and format, from 2005-09 matches (before every season scored here)."""
    def curves(d, odd):
        q = d.q.fillna(0).to_numpy(float); x = np.column_stack([np.ones(len(d)), d.wta, d.bo5]); t = np.tanh(q / 2)
        return np.hstack([x * c[:, None] for c in ((t, t ** 3) if odd else (np.ones(len(d)), abs(q), q ** 2))])
    t = d[(d.year < 2010) & d.done & d.q.notna()]
    fit = lambda odd, y: curves(d, odd) @ np.linalg.lstsq(curves(t, odd), y.to_numpy(float), rcond=None)[0]
    return fit(True, t.margin), fit(False, abs(t.margin)), fit(False, t.total)


def table(d=None, K=28.0, n=12.0, half=180.0):
    d = matches() if d is None else d; d["wta"], d["year"] = (d.tour == "wta") * 1.0, d.day.dt.year
    d["e_m"], d["e_s"], d["e_t"] = expected(d)
    d["r_dom"], d["r_tight"], d["r_long"] = (d.margin - d.e_m).where(d.done & d.q.notna()), (abs(d.margin) - d.e_s).where(d.done & d.q.notna()), (d.total - d.e_t).where(d.done & d.q.notna())
    elo, selo, form = defaultdict(lambda: 1500.0), defaultdict(lambda: 1500.0), {}; games = defaultdict(int); out = np.zeros((len(d), 5))
    def get(p, day):
        if p not in form: return np.zeros(3)
        s, w, last = form[p]; k = .5 ** ((day - last) / half); return s * k / (w * k + n)
    dd = (d.day - d.day.min()).dt.days.to_numpy(); p1, p2, sf, won = d.p1.to_numpy(), d.p2.to_numpy(), d.surf.to_numpy(), d.won.to_numpy(); R = d[["r_dom", "r_tight", "r_long"]].to_numpy(); q = d.q.to_numpy()
    i = 0
    while i < len(d):
        j = i
        while j < len(d) and dd[j] == dd[i]: j += 1
        for k in range(i, j):      # everyone's numbers before the day starts
            a, b = p1[k], p2[k]; e = (elo[a] - elo[b] + selo[a, sf[k]] - selo[b, sf[k]]) / 2; fa, fb = get(a, dd[k]), get(b, dd[k]); out[k] = e * np.log(10) / 400, fa[0] - fb[0], fa[1] + fb[1], fa[2] + fb[2], min(games[a], games[b])
        for k in range(i, j):
            a, b = p1[k], p2[k]
            if won[k] != won[k]: continue      # a match being priced, not a result
            for T, x, y in ((elo, a, b), (selo, (a, sf[k]), (b, sf[k]))): g = K * (won[k] - 1 / (1 + 10 ** ((T[y] - T[x]) / 400))); T[x] += g; T[y] -= g
            games[a] += 1; games[b] += 1
            if np.isfinite(R[k]).all():
                for p, v in ((a, R[k]), (b, R[k] * [-1, 1, 1])):
                    s, w, last = form.get(p, (np.zeros(3), 0.0, dd[k])); f = .5 ** ((dd[k] - last) / half); form[p] = (s * f + v, w * f + 1, dd[k])
        i = j
    d[["elo", "dom", "tight", "long", "n"]] = out; d.attrs["state"] = (dict(elo), dict(selo), form, d.day.min(), dict(games)); return d


def inputs(d, L, habits=HABITS):
    """Every regression sees the match odds as a curve. Habits that act on both players alike matter in the direction of the handicap."""
    q = d.q.to_numpy(float); c = [np.ones(len(d)), d.wta, d.bo5]; X = [v * np.asarray(u) for u in c for v in (np.ones(len(d)), q, q * abs(q), abs(q))]
    add = {"elo": d.elo - q, "dom": d.dom, "tight": d.tight, "long": d.long, "surf": (d.surf == "G") * 1.0}
    for h in habits: X.append(np.asarray(add[h], float)); X.append(np.asarray(add[h] * abs(q)) if h in ("tight", "long") else np.asarray(add[h] * d.bo5))
    return np.column_stack(X).astype(float)


def fit(X, y, lam=5.0):
    sd = X.std(0); sd[sd < 1e-9] = 1; Z, w = X / sd, np.zeros(X.shape[1])
    for _ in range(12): p = sig(Z @ w); w -= np.linalg.solve((Z * (p * (1 - p))[:, None]).T @ Z + lam * np.eye(len(w)), Z.T @ (p - y) + lam * w)
    return w / sd


def mirror(d): return d.assign(q=-d.q, elo=-d.elo, dom=-d.dom, margin=-d.margin)      # the same matches seen from player 2, so neither seat is favored
def learn(d, habits=HABITS):
    t = d[d.done & d.q.notna() & (d.n >= 10)]; t = pd.concat([t, mirror(t)]); return {L: fit(inputs(t, L, habits), (t.margin + L > 0).to_numpy(float)) for L in LINES if L < 0}


def cover(d, W, L, habits=HABITS):
    """Chance that player 1 plus L games wins."""
    return sig(inputs(d, L, habits) @ W[L]) if L < 0 else 1 - sig(inputs(mirror(d), -L, habits) @ W[-L])


# ---- Polymarket US: real prices to buy either side of every handicap, July to November 2026
FEE, WIDTH, MIN_EV, FAR = .0695, 6, 3.0, 15      # fee rate; widest quote used, least expected profit and largest gap to the price, in cents (further off means a stale quote)
def key(name, tour):
    """Full name -> the spellings tennis-data might use ("Felix Auger-Aliassime" -> "auger aliassime f")."""
    t = "".join(c if c.isalpha() else " " for c in unicodedata.normalize("NFD", str(name)) if not unicodedata.combining(c)).lower().split()
    return [tour + "".join(t[k:]) + t[0][0] for k in range(1, len(t))]


def prices(d):
    """Every spread market with its match's inputs as of that day. d = matches()."""
    m = pd.read_csv("data/tennis/us_prices.csv.gz"); ev = m[m.type == "match_winner"].drop_duplicates("event").copy(); ev["tour"] = ev.event.str[:3]
    clean = lambda p: p[:3] + "".join(c for c in unicodedata.normalize("NFD", p[3:]).lower() if c.isalpha() and not unicodedata.combining(c)); known = {clean(p): p for p in pd.concat([d.p1, d.p2]).unique()}
    for n in ("1", "2"): ev["p" + n] = [next((known[k] for k in key(x, t) if k in known), None) for x, t in zip(ev["team" + n], ev.tour)]
    ev["bo5"] = ev.event.map(m[m.type == "match_total_games"].groupby("event").line.max()).ge(33) & (ev.tour == "atp") * 1.0; ev["day"] = pd.to_datetime(ev.start, utc=True).dt.tz_localize(None).dt.normalize()
    ev = ev[ev.p1.notna() & ev.p2.notna()]; rows = ev[["event", "tour", "p1", "p2", "day"]].assign(bo5=ev.bo5.astype(float), surf="Hard", done=False, q=np.nan, won=np.nan)
    x = table(pd.concat([d, rows]).sort_values("day", kind="stable").reset_index(drop=True)); x.attrs = {}; x = x[x.event.notna()].set_index("event")[["bo5", "wta", "elo", "tight", "dom", "long", "margin", "n", "day", "tour"]]
    s = m[m.type == "match_games_spread"].merge(x, left_on="event", right_index=True); w = ev.set_index("event")
    return s, w


def bets(s, w, W, h, habits=HABITS):
    """One bet a match: the side and handicap with the most expected profit at the prices h hours before the start."""
    s = s.assign(l=s[f"l_{h}"], s_=s[f"s_{h}"]); a, b = s.event.map(w[f"l_{h}"]), s.event.map(w[f"s_{h}"]); mid = (a + 100 - b) / 200
    # a quote of 0-4c is an empty book, not a price
    s = s.assign(q=lg(mid.clip(.02, .98))); ok = (a + b - 100).between(0, WIDTH) & (s.l + s.s_ - 100).between(0, WIDTH) & s.l.between(5, 95) & s.s_.between(5, 95) & s.line.isin(LINES) & (s.n >= 10); s = s[ok].copy(); s["surf"] = "H"
    s["p"] = np.nan
    for L in LINES: k = s.line == L; s.loc[k, "p"] = cover(s[k], W, L, habits) if k.any() else np.nan
    fee = lambda c: FEE * c * (100 - c) / 100; el, es = 100 * s.p - s.l - fee(s.l), 100 * (1 - s.p) - s.s_ - fee(s.s_); long = el >= es
    s = s.assign(ev=np.maximum(el, es), long=long, cost=np.where(long, s.l + fee(s.l), s.s_ + fee(s.s_)), pay=np.where(long, 100 * s.won, 100 * (1 - s.won)), gap=abs(100 * s.p - (s.l + 100 - s.s_) / 2)); s = s[s.gap <= FAR]
    return s.sort_values("ev", ascending=False).drop_duplicates("event"), s


def show(z):
    r = (z.pay - z.cost); return f"{len(z)} bets, right {(z.pay > 50).mean() * 100:.1f}%, paid {z.cost.mean():.1f}c, ROI {r.sum() / z.cost.sum() * 100:+.1f}% +- {r.std() / max(len(z), 1) ** .5 / z.cost.mean() * 100:.1f}" if len(z) else "no bets"


if __name__ == "__main__":
    raw = matches(); d = table(raw.copy()); d.attrs = {}; ok = d[d.done & d.q.notna() & (d.n >= 10)]
    W, W0 = learn(ok[ok.year.isin(EVEN)]), learn(ok[ok.year.isin(EVEN)], [])
    for name, x in (("odd years 2011-21", ok[ok.year.isin(range(2011, 2022, 2))]), ("2022-26", ok[ok.year >= 2022])):
        for L in (-4.5, -7.5, 4.5, 7.5):
            p, b, y = cover(x, W, L), cover(x, W0, L, []), x.margin + L > 0; g = p - b; z = abs(g) >= .03
            print(f"{name} handicap {L:+}: loss {-np.log(np.where(y, p, 1 - p)).mean():.4f} vs odds alone {-np.log(np.where(y, b, 1 - b)).mean():.4f}; when 3+ points apart ({z.sum()}), results moved {((y - b) * np.sign(g))[z].mean() * 100:+.1f} our way, we said {abs(g)[z].mean() * 100:.1f}")
        # a fair spread from the odds alone: the handicap nearest 50%, and which side of it our habits like
        P0, P = (np.column_stack([cover(x, w, L, hb) for L in LINES]) for w, hb in ((W0, []), (W, HABITS))); k = abs(P0 - .5).argmin(1); i = np.arange(len(x)); g = P[i, k] - P0[i, k]; won = (x.margin.to_numpy() + np.array(LINES)[k] > 0) == (g > 0); near = abs(P0[i, k] - .5) < .06
        print(f"{name} right side of the odds-implied spread:", "  ".join(f"{e}+ points: {won[(abs(g) >= e / 100) & near].mean() * 100:.1f}% of {((abs(g) >= e / 100) & near).sum()}" for e in (2, 4, 6)))
    W = learn(ok[ok.day < "2026-07-01"]); W0 = learn(ok[ok.day < "2026-07-01"], []); s, w = prices(raw)
    for h in ("6", "3", "1", "0"):
        for n, w_, hb in (("with habits", W, HABITS), ("odds only", W0, [])): one, every = bets(s, w, w_, h, hb); print(f"Polymarket US {h}h before, {n}: {show(one[one.ev >= MIN_EV])} | of {len(one)} matches with a usable spread price")
