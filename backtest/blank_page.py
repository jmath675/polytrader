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
Weekly walk-forward. Bets after Dec 21 2026 are the clean test and print on their own line.

python -m backtest.blank_page
"""
import json
import os
import time
import numpy as np
import pandas as pd
from backtest.engine import FEE, copy_roi, drop_postponed

DATA = os.path.join(os.path.dirname(__file__), "us_copies_wide.csv.gz")
SPORTS = "nba mlb nhl cbb nfl cfb cs2 lol wnba dota2".split()   # two-way markets only: a soccer "no" has no clean other side
FEATS = ["skill", "same", "opp", "crowd", "pre"]
WEEK, START, CLEAN = 7 * 86400, pd.Timestamp("2025-10-29").timestamp(), pd.Timestamp("2026-12-22").timestamp()
WARMUP, MIN_FIT = 8, 4   # weeks of history before skills are scored, then weeks of scored bets before the first fit
fee = lambda p: FEE * p * (1 - p)
# weeks run Wednesday to Tuesday and use results known by the Sunday before: what the Tuesday job can really know (its data stops 2 days back)
known = lambda w: START + w * WEEK - 3 * 86400


def load():
    d = drop_postponed(pd.read_csv(DATA)).dropna(subset=["clv_c", "us_opp30", "us_before"])
    d["sport"], d["mt"] = d.title.str.split().str[0], d.title.str.split().str[1]
    d["ask"], d["other"] = d.us_ask30, d.us_opp30
    d["mid"], spread = (d.ask + 1 - d.other) / 2, d.ask + d.other - 1
    # shortcut: a real two-sided book is within 5c, and near the trader's own price; anything else is an empty or mismatched book
    d = d[d.sport.isin(SPORTS) & d.payout.isin([0, 1]) & spread.between(0, .05) & ((d.mid - d.price).abs() <= .05) & (d.hours_before > 1 / 60)].copy()
    d["close"] = d.ask + d.clv_c / 100
    d["move"], d["pre"] = d.close - d.mid, d.ask - d.us_before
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


def board(d, w):
    """(skill per bettor, per bettor x sector, spread, ranked list of the bettors active in the last 8 weeks) as known when week w begins."""
    past = d[d.settled < known(w)]
    t, c, sd = skills(past)
    act = past[past.ts > START + (w - 8) * WEEK][["trader", "sport"]].drop_duplicates()
    act["skill"] = act.trader.map(t).values + c.reindex(pd.MultiIndex.from_frame(act)).fillna(0).values
    act["rank"] = act.groupby("sport").skill.rank(ascending=False)
    return t, c, sd, act


def ranked(d):
    """Each bet with its bettor's skill and rank as known when its week began (from the 9th week of data on)."""
    parts = []
    for w in range(d.wk.min() + WARMUP, d.wk.max() + 1):
        b = d[d.wk == w].copy()
        assert not len(b) or known(w) < b.ts.min(), "look-ahead"
        t, c, sd, act = board(d, w)
        b["skill"] = b.trader.map(t).fillna(0) + pd.Series(c.reindex(pd.MultiIndex.from_frame(b[["trader", "sport"]])).values, b.index).fillna(0)
        b["rank"] = b[["trader", "sport"]].merge(act[["trader", "sport", "rank"]], how="left")["rank"].values
        parts.append(b)
    return pd.concat(parts).sort_values("ts"), sd


def walk(d):
    w0 = d.wk.min() + WARMUP
    s, sd = ranked(d)
    s = crowd(s)
    s["pred"] = np.nan
    X = np.c_[np.ones(len(s)), s[FEATS]]
    for w in range(w0 + MIN_FIT, d.wk.max() + 1):
        tr = (s.settled < known(w)).values
        beta = np.linalg.lstsq(X[tr], s.move.values[tr], rcond=None)[0]
        s.loc[s.wk == w, "pred"] = X[(s.wk == w).values] @ beta
    return s.dropna(subset=["pred"]), sd, dict(zip(["base"] + FEATS, beta.round(4)))


COUNTS = (1, 2, 3, 5, 10, 20, np.inf)


def best_counts(s, w):
    """{sport + bet type: how many bettors to follow in week w}: the number with the best edge at the close so far (mean less one
    standard error, 30+ settled bets), leaving out types where no number is above zero. s = output of ranked()."""
    s, best = s[(s.skill > 0) & (s.settled < known(w))], {}
    for n in COUNTS:
        b = s[s["rank"] <= n].drop_duplicates(["event", "sport"])
        g = copy_roi(b.ask, b.close).groupby(b.sport).agg(["mean", "std", "size"])
        g = g[g["size"] >= 30]
        for k, v in (g["mean"] - g["std"] / g["size"] ** .5).items():
            if v > max(0, best.get(k, (0,))[0]): best[k] = (v, n)
    return {k: n for k, (_, n) in best.items()}


def picks(d, s, w):
    """[(sport + bet type, bettor)] to follow in week w."""
    act, best = board(d, w)[3], best_counts(s, w)
    act = act[(act.skill > 0) & (act["rank"] <= act.sport.map(best))].sort_values(["sport", "rank"])
    return list(zip(act.sport, act.trader))


def repick(d, s, saved={}):
    """The bets of the re-pick strategy, one a game. Weeks in `saved` ({week number: picks}) use the picks the bot really followed."""
    out = []
    for w in range(s.wk.min() + MIN_FIT, s.wk.max() + 1):
        b = s[s.wk == w]
        out.append(b[b.set_index(["sport", "trader"]).index.isin(saved[w] if w in saved else picks(d, s, w))])
    b = pd.concat(out).sort_values("ts").drop_duplicates("event")
    return b.assign(fair=copy_roi(b.ask, b.close), roi=copy_roi(b.ask, b.payout))


def check_no_hindsight(d, bets, cut):
    """Scramble every result known only after the week `cut` begins: bets placed before that week ends must not change."""
    x, rng = d.copy(), np.random.default_rng(0)
    late = x.settled >= known(cut)
    for c in ("close", "payout"): x.loc[late, c] = rng.permutation(x.loc[late, c].values)
    x["move"] = x.close - x.mid
    ids = lambda b: b[b.wk <= cut][["trader", "ts", "event", "title", "ask"]].reset_index(drop=True)
    again = ids(repick(x, ranked(x)[0]))
    assert len(again) and again.equals(ids(bets)), "hindsight"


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
    # proposed group, picked after seeing results (ideas.csv blank_page_sectors): the best-scored bettor in each, one bet a game, no cost test
    s = ranked(d.assign(sport=d.sport + " " + d.mt))[0]
    g = s[(s.wk >= s.wk.min() + MIN_FIT) & s.sport.isin(["nba ml", "cbb ml", "mlb total"]) & (s["rank"] == 1) & (s.skill > 0)].drop_duplicates("event")
    g = g.assign(roi=copy_roi(g.ask, g.payout), fair=copy_roi(g.ask, g.close))
    print("== group: nba moneyline, cbb moneyline, mlb totals, top bettor in each")
    line("all", g[g.ts < CLEAN])
    line("AFTER DEC 21", g[g.ts >= CLEAN])
    x = d.assign(sport=d.sport + " " + d.mt)
    check_no_hindsight(x, repick(x, s), s.wk.max() - 8)
    path = os.path.join(os.path.dirname(__file__), "..", "state", "repick.json")
    saved = json.load(open(path)) if os.path.exists(path) else {}
    week = lambda w: str(pd.Timestamp(START + w * WEEK, unit="s").date())
    w = int((time.time() + 86400 - START) // WEEK)   # the week the bot is in, or the one starting tomorrow when the Tuesday job runs
    if week(w) not in saved and d.ts.max() >= known(w) - 86400:   # written once and never changed; stale data writes nothing, so nothing is bet
        full = pd.read_csv(os.path.join(os.path.dirname(__file__), "copy_wallets.csv.gz")).drop_duplicates("trader").set_index("trader").wallet
        name = pd.read_csv(os.path.join(os.path.dirname(__file__), "trader_rules.csv")).dropna(subset=["name"]).drop_duplicates("trader").set_index("trader").name
        saved[week(w)] = [dict(sector=k, trader=t, wallet=full[t], name=name.get(t, t)) for k, t in picks(x, s, w)]
        json.dump(saved, open(path, "w"), indent=1)
    b = repick(x, s, {w: [(p["sector"], p["trader"]) for p in saved[week(w)]] for w in range(s.wk.max() + 1) if week(w) in saved})
    print("== repick: sectors and numbers chosen each week from earlier weeks only")
    print(f"now following ({max(saved, default='-')}):", ", ".join(f"{p['name']} in {p['sector']}" for p in saved[max(saved)]) if saved else "nobody")
    line("all", b[b.ts < CLEAN])
    line("AFTER DEC 21", b[b.ts >= CLEAN])
