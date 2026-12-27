"""Following (and fading) bettors, designed from scratch. Design and pass mark written before any result was seen (Dec 25 2026).

One question per bet: given everyone who has bet this game so far, where will the price close, and is that worth the cost now?
1. Skill = how far the price moves the trader's way AFTER we could have copied (our 30s mid to the close), averaged per game,
   shrunk by how much of the spread between traders is luck (empirical Bayes: trader, then trader x sport). No minimum record,
   no top N, no lookback: thin records shrink to zero by themselves. Close, not profit: payout moves 0.96c per 1c of close.
2. Expected move = regression on this trader's skill, the summed skill already on each side, the head count and the last move.
   Fitted only on earlier weeks, with skills that were themselves known at the time.
3. Follow when the expected move beats half spread + fee. Fade (buy the other side at its real ask) when the opposite does.
   First bet that clears wins the game, one bet a game, flat stake.
PASS = 300+ bets, net edge at the close >= +1% with its 90% range above zero, and real ROI above zero.
RESULT (Dec 25): failed on all sports and on every sport alone (ideas.csv `blank_page`, `blank_page_by_sport`). The first NBA-only run
looked like a pass because of a look-ahead bug, since fixed. Added after seeing it: SIGNAL = first bet a game with an expected move over 1c, before
any cost, which only a resting order could use. It holds up on the clean bets if, at 400+ games, the 90% range of its move is above zero.
PRICE GAP (Dec 27): the same model plus how far the US price sits under the trader's own price, and the book's width. First rule to clear the
pass mark on old bets, but it was tried after about 15 others. CLEAN TEST, set before any newer bet was seen: the same pass mark on bets after Dec 21.
Weekly walk-forward. Bets after Dec 21 2026 are the clean test and print on their own line.

python -m backtest.blank_page
"""
import json
import os
import numpy as np
import pandas as pd
from backtest.engine import FEE, copy_roi, drop_postponed, known_since

DATA = os.path.join(os.path.dirname(__file__), "us_copies_wide.csv.gz")
SPORTS = "nba mlb nhl cbb nfl cfb cs2 lol wnba dota2".split()   # two-way markets only: a soccer "no" has no clean other side
FEATS = ["skill", "same", "opp", "crowd", "pre"]
GAP = FEATS + ["gap", "spr"]
BOT = ["skill", "pre", "gap", "spr"]   # what the bot can see live (no crowd)
BOT_TOP = 150   # bettors it watches
MODEL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state", "gap_model.json")
WEEK, START, CLEAN = 7 * 86400, pd.Timestamp("2025-11-01").timestamp(), pd.Timestamp("2026-12-22").timestamp()
WARMUP, MIN_FIT = 8, 4   # weeks of history before skills are scored, then weeks of scored bets before the first fit
fee = lambda p: FEE * p * (1 - p)


def load():
    d = drop_postponed(pd.read_csv(DATA))
    d["known"] = known_since(d)
    d = d.dropna(subset=["clv_c", "us_opp30", "us_before"])
    d["sport"], d["mt"] = d.title.str.split().str[0], d.title.str.split().str[1]
    d["ask"], d["other"] = d.us_ask30, d.us_opp30
    d["mid"], spread = (d.ask + 1 - d.other) / 2, d.ask + d.other - 1
    # shortcut: a real two-sided book is within 5c, and near the trader's own price; anything else is an empty or mismatched book
    d = d[d.sport.isin(SPORTS) & d.payout.isin([0, 1]) & spread.between(0, .05) & ((d.mid - d.price).abs() <= .05) & (d.hours_before > 1 / 60)].copy()
    d["close"] = d.ask + d.clv_c / 100
    d["move"], d["pre"] = d.close - d.mid, d.ask - d.us_before
    d["gap"], d["spr"] = d.price - d.mid, d.ask + d.other - 1
    d["settled"] = d.ts + d.hours_before * 3600 + 4 * 3600
    d["wk"] = ((d.ts - START) // WEEK).astype(int)
    # payout only says which moneyline bets are on the same team; the model never sees whether that team won
    d["side"] = np.where(d.mt == "ml", d.payout.astype(int).astype(str), d.sector.str.split().str[-1])
    return d.sort_values("ts").reset_index(drop=True)


def shrink(x, by):
    """Mean of x per group, pulled to zero by the share of the between-group spread that is luck. Returns (posterior, true sd)."""
    g = x.groupby(by).agg(["mean", "size", "var"])
    s2 = (g["var"] * (g["size"] - 1)).sum() / max((g["size"] - 1).sum(), 1)
    w = g["size"]
    tau2 = max(0, ((w * g["mean"] ** 2).sum() - len(g) * s2) / w.sum())
    return g["mean"] * tau2 / (tau2 + s2 / w), tau2 ** .5


def skills(past):
    """Posterior skill per (trader, sport) and per trader, from one averaged move per trader x game."""
    g = past.groupby(["trader", "sport", "event"]).move.mean().reset_index()
    g["r"] = g.move - g.groupby("sport").move.transform("mean")
    t, sd = shrink(g.r, g.trader)
    g["r2"] = g.r - g.trader.map(t)
    c, _ = shrink(g.r2, [g.trader, g.sport])
    return t, c, sd


def crowd(d):
    """Skill and head count already on each side of the same market when each bet lands."""
    seen, out = {}, np.zeros((len(d), 3))
    for i, (k, s, v) in enumerate(zip(d.event.astype(str) + d.title, d.side, d.skill)):
        m = seen.setdefault(k, {})
        for q, (tot, n) in m.items():
            out[i, 0 if q == s else 1] += tot
            out[i, 2] += n if q == s else -n
        tot, n = m.get(s, (0, 0)); m[s] = (tot + v, n + 1)
    d["same"], d["opp"], d["crowd"] = out[:, 0], out[:, 1], np.sign(out[:, 2]) * np.log1p(np.abs(out[:, 2]))
    return d


def walk(d, feats=FEATS):
    t0, sds, parts, w0 = START, [], [], d.wk.min() + WARMUP   # a fixed start: one taken from a single sport's first bet let later results leak in
    for w in range(w0, d.wk.max() + 1):
        b = d[(d.wk == w) & (d.known <= d.ts)].copy()
        past = d[(d.settled < t0 + w * WEEK) & (d.known <= t0 + w * WEEK)]
        assert not len(b) or past.settled.max() < b.ts.min(), "look-ahead"
        t, c, sd = skills(past)
        b["skill"] = b.trader.map(t).fillna(0) + pd.Series(c.reindex(pd.MultiIndex.from_frame(b[["trader", "sport"]])).values, b.index).fillna(0)
        act = past[past.ts > t0 + (w - 8) * WEEK][["trader", "sport"]].drop_duplicates()   # rank only bettors active in the last 8 weeks
        act["rank"] = (act.trader.map(t).values + c.reindex(pd.MultiIndex.from_frame(act)).fillna(0)).groupby(act.sport.values).rank(ascending=False).values
        best = (act.trader.map(t).values + c.reindex(pd.MultiIndex.from_frame(act[["trader", "sport"]])).fillna(0)).groupby(act.trader.values).max()
        b["srank"] = b.trader.map(best.rank(ascending=False))
        b["rank"] = b[["trader", "sport"]].merge(act, how="left")["rank"].values
        sds.append(sd); parts.append(b)
    s = crowd(pd.concat(parts).sort_values("ts"))
    s, beta = fit(s, feats, w0 + MIN_FIT)
    return s, sds[-1], beta


def fit(s, feats, w1):
    s["pred"] = np.nan
    X = np.c_[np.ones(len(s)), s[feats]]
    for w in range(w1, s.wk.max() + 1):
        tr = (s.settled < START + w * WEEK).values
        beta = np.linalg.lstsq(X[tr], s.move.values[tr], rcond=None)[0]
        s.loc[s.wk == w, "pred"] = X[(s.wk == w).values] @ beta
    return s.dropna(subset=["pred"]), dict(zip(["base"] + feats, beta.round(4)))


def bot_rule(s, col):
    """The gap_usgate paper book: top bettors' moneylines, worth it at the 30s ask AND at the later ask `col` that we pay."""
    s = s[(s.mt == "ml") & (s.srank <= BOT_TOP) & (s.hours_before >= .25) & (s.sector != "nba ml fav") & s[col].between(.01, .99)]
    ev = lambda p: s.pred - (p - s.mid) - fee(p)
    x = s[(ev(s.ask) > 0) & (ev(s[col]) > 0) & ((s[col] - s.ask).abs() <= .05)].drop_duplicates("event")
    return x.assign(roi=copy_roi(x[col], x.payout), fair=copy_roi(x[col], x.close))


def simple_rule(s, col="us_5m", top=25, cheaper=.01):
    """No model: the top bettors' moneylines, only while the US ask is 1c+ under what they paid, at 30s and when we buy."""
    s = s[(s.mt == "ml") & (s.srank <= top) & (s.hours_before >= .25) & (s.sector != "nba ml fav")]
    x = s[(s.price - s.ask >= cheaper - 1e-9) & (s.price - s[col]).between(cheaper - 1e-9, .05)].drop_duplicates("event")
    return x.assign(roi=copy_roi(x[col], x.payout), fair=copy_roi(x[col], x.close))


def export(d, beta, path=MODEL):
    """Weights and the top bettors' skill per sport for the bot, from everything settled so far."""
    now = d.settled.max()
    past = d[d.known <= now]
    t, c, _ = skills(past)
    act = past[past.ts > past.ts.max() - 8 * WEEK][["trader", "sport"]].drop_duplicates()
    act["skill"] = act.trader.map(t).values + c.reindex(pd.MultiIndex.from_frame(act)).fillna(0).values
    top = act.groupby("trader").skill.max().nlargest(BOT_TOP).index
    full = pd.read_csv(os.path.join(os.path.dirname(__file__), "copy_wallets.csv.gz")).set_index("trader").wallet
    out = {}
    for r in act[act.trader.isin(top) & act.trader.isin(full.index)].itertuples(): out.setdefault(full[r.trader], {})[r.sport] = round(r.skill, 5)
    with open(path, "w") as f:
        json.dump({"data_to": str(pd.Timestamp(d.ts.max(), unit="s").date()), "beta": {k: float(v) for k, v in beta.items()}, "skills": out}, f, indent=1, sort_keys=True)
    return out


def bets(s):
    """Both choices for every bet: follow at the ask, or fade at the other side's ask."""
    f = s.assign(kind="follow", px=s.ask, ev=s.pred - (s.ask - s.mid) - fee(s.ask), win=s.payout, cl=s.close)
    o = s.assign(kind="fade", px=s.other, ev=-s.pred - (s.other - 1 + s.mid) - fee(s.other), win=1 - s.payout, cl=1 - s.close)
    a = pd.concat([f, o])
    a["roi"], a["fair"] = copy_roi(a.px, a.win), copy_roi(a.px, a.cl)
    return a


def line(name, b, seed=1):
    if not len(b): return print(f"{name}: 0 bets")
    g, rng = b.groupby("wk")[["fair", "roi"]].sum().assign(n=b.groupby("wk").size()).values, np.random.default_rng(seed)
    x = g[rng.integers(0, len(g), (2000, len(g)))].sum(1)
    lo, hi = np.percentile(x[:, :2] / x[:, 2:], [5, 95], axis=0) * 100
    print(f"{name}: {len(b)} bets, at close {b.fair.mean():+.2%} [{lo[0]:+.1f}, {hi[0]:+.1f}], real {b.roi.mean():+.2%} [{lo[1]:+.1f}, {hi[1]:+.1f}]")


def signal(name, s):
    g = s[s.pred > .01].drop_duplicates("event")
    if not len(g): return print(f"{name}: 0 games")
    w = g.groupby("wk").move.agg(["sum", "size"]).values
    x = w[np.random.default_rng(1).integers(0, len(w), (2000, len(w)))].sum(1)
    lo, hi = np.percentile(x[:, 0] / x[:, 1], [5, 95]) * 100
    print(f"{name}: {len(g)} games, move {g.move.mean() * 100:+.2f}c [{lo:+.2f}, {hi:+.2f}], result {(g.payout - g.mid).mean() * 100:+.2f}c")


def check():
    """Self-check: shrinkage keeps real skill and kills pure luck; the crowd only sees earlier bets."""
    rng = np.random.default_rng(0)
    who = np.repeat(np.arange(400), 50)
    assert shrink(pd.Series(rng.normal(0, 3, 20000)), who)[1] < .2
    assert abs(shrink(pd.Series(rng.normal(0, 3, 20000) + np.repeat(rng.normal(0, 1, 400), 50)), who)[1] - 1) < .15
    c = crowd(pd.DataFrame(dict(event=[1, 1, 1], title="x", side=["a", "a", "b"], skill=[1., 2., 5.])))
    assert c.same.tolist() == [0, 1, 0] and c.opp.tolist() == [0, 0, 3]


def report(name, d):
    print(f"== {name}")
    s, sd, beta = walk(d)
    a = bets(s)
    old = a[a.ts < CLEAN]
    first = lambda q: q[q.ev > 0].sort_values("ts").drop_duplicates("event")
    f = old[old.kind == "follow"]
    print(f"true skill spread between traders {sd * 100:.2f}c, cost to copy {(f.px - f.mid + fee(f.px)).mean() * 100:.2f}c")
    q = pd.qcut(f.pred, 10, labels=False, duplicates="drop")
    print("expected move c by tenth", (f.pred.groupby(q).mean() * 100).round(2).tolist(), "\nactual", (f.move.groupby(q).mean() * 100).round(2).tolist())
    line("PASS TEST both", first(old))
    for k in ("follow", "fade"): line(k, first(old[old.kind == k]))
    line("follow everyone", f.drop_duplicates("event"))
    line("AFTER DEC 21", first(a[a.ts >= CLEAN]))
    dogs = lambda q: q[(q.mt == "ml") & (q.px < .5) & (q.hours_before > 24)]   # found after seeing results (blank_page_nba_who): watch only
    line("ml underdogs 24h+ out", dogs(first(old)))
    line("ml underdogs 24h+ out, AFTER DEC 21", dogs(first(a[a.ts >= CLEAN])))
    top3 = lambda q: first(q[(q.kind == "follow") & (q["rank"] <= 3)])   # 3 picked after seeing results (blank_page_topn): watch only
    line("top 3 bettors", top3(old))
    line("top 3 bettors, AFTER DEC 21", top3(a[a.ts >= CLEAN]))
    signal("SIGNAL before costs", s[s.ts < CLEAN])
    signal("SIGNAL AFTER DEC 21", s[s.ts >= CLEAN])


if __name__ == "__main__":
    check()
    d = load()
    report("all sports", d)
    report("nba only", d[d.sport == "nba"].reset_index(drop=True))
    print("== all sports, price gap added")
    s = walk(d, GAP)[0]
    a = bets(s)
    old, new = a[a.ts < CLEAN], a[a.ts >= CLEAN]
    first = lambda q: q[q.ev > 0].sort_values("ts").drop_duplicates("event")
    line("both", first(old)); line("follow", first(old[old.kind == "follow"]))
    late = first(old[(old.kind == "follow") & old.us_ask60.notna()])
    line("follow, paying the 60s ask", late.assign(roi=copy_roi(late.us_ask60, late.win), fair=copy_roi(late.us_ask60, late.cl)))
    line("CLEAN TEST, AFTER DEC 21, both", first(new)); line("AFTER DEC 21, follow", first(new[new.kind == "follow"]))
    print(f"== bot rule (paper book gap_usgate): top {BOT_TOP} bettors' moneylines, worth it at 30s and when we buy")
    s, beta = fit(s.copy(), BOT, s.wk.min() + 1)
    for n, col in (("buying at 60s", "us_ask60"), ("buying at 5 min", "us_5m")):
        x = bot_rule(s, col)
        line(n, x[x.ts < CLEAN]); line(n + ", AFTER DEC 21", x[x.ts >= CLEAN])
    x = simple_rule(s)
    line("simple rule (top 25, US 1c+ cheaper), 5 min", x[x.ts < CLEAN]); line("simple rule, AFTER DEC 21", x[x.ts >= CLEAN])
    print("weights", beta, "|", len(export(d, beta)), "bettors saved for the bot")
    # proposed group, picked after seeing results (ideas.csv blank_page_sectors): the best-scored bettor in each, one bet a game, no cost test
    s = walk(d.assign(sport=d.sport + " " + d.mt))[0]
    g = s[s.sport.isin(["nba ml", "cbb ml", "mlb total"]) & (s["rank"] == 1) & (s.skill > 0)].drop_duplicates("event")
    g = g.assign(roi=copy_roi(g.ask, g.payout), fair=copy_roi(g.ask, g.close))
    print("== group: nba moneyline, cbb moneyline, mlb totals, top bettor in each")
    line("all", g[g.ts < CLEAN])
    line("AFTER DEC 21", g[g.ts >= CLEAN])
