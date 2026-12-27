"""Every past copy-trading strategy, unchanged, on both saved data sets. python -m backtest.retest updates strategies.csv (~1 min)

Main set: Nov 2025 on, Polymarket US ask 30s after the trader, plus the closing price. Older set: Oct 2024 - Oct 2025, the
trader's own price, no closing price, so rules about US prices, delay or closing price can only run on the main set.
PASS, set Dec 24 before any result was seen: 300+ bets, the 90% ROI range (weeks resampled) above zero and won > needed, on
BOTH sets, and a positive return at the closing price on the main set. One set only can never be more than "main set only".

FADE (Dec 24): the other side of the same bets, flat stakes, one bet a game, same pass mark. The main set has the other side's real
ask (us_opp30), books over 6c wide skipped. The older set has no US price, so it pays 1 - the trader's price + the main set's average
gap for that sport and bet type. lean_* rows bet every game where any trader took that lean, first bet of the game only.
"""
import os
import sys
from concurrent.futures import ProcessPoolExecutor
import numpy as np
import pandas as pd
from . import engine as E
from .engine import DAY, FEE

HERE = os.path.dirname(os.path.abspath(__file__))
SETS = {"main": "us_copies_wide.csv.gz", "older": "us_copies_intl.csv.gz"}
NAMED = os.path.join(HERE, "us_copies_named.csv.gz")   # hand-picked traders; hot = HomeRunHazard was up $210k+ over the 7 days before
OUT = os.path.join(os.path.dirname(HERE), "strategies.csv")   # every strategy: retested or not, and its ROI
COLS = "id strategy type retested retested_on result roi roi_low roi_high bets won needed roi_by_closing_price roi_older_data bets_older_data note fade fade_roi fade_low fade_high fade_bets fade_by_closing_price fade_roi_older fade_low_older fade_note".split()
PAIR, SM = ["trader", "sport"], ["trader", "sm"]


def data(which):
    return prices(raw(which))


def raw(which):
    d = E.drop_postponed(pd.read_csv(os.path.join(HERE, SETS[which])))
    d["known"] = E.known_since(d)
    return d[d.n120 <= 6000].copy()


def gaps():
    """Average ask + other side's ask - 1 per sport and bet type on the main set, books up to 6c wide."""
    d = raw("main")
    g = d.us_ask30 + d.us_opp30 - 1
    ok = g.between(-.01, .06)
    return g[ok].groupby(d.title[ok]).mean().to_dict() | {"all": g[ok].mean()}


def fade_prices(d):
    """Adds what the other side costs and returns; NaN when its book is missing or over 6c wide."""
    if "us_opp30" in d: opp = d.us_opp30.where((d.us_ask30 + d.us_opp30 - 1).between(-.01, .06))
    else: opp = 1 - d.us_ask30 + d.title.map(GAP).fillna(GAP["all"])
    d["f_need"] = opp + FEE * opp * (1 - opp)
    d["f_roi"], d["f_fair"] = (1 - d.payout) / d.f_need - 1, (1 - d.us_ask30 - d.clv_c.astype(float) / 100) / d.f_need - 1
    return d


def faded(b):
    """The same bets from the other side."""
    return b[b.f_need.notna()].assign(roi=lambda x: x.f_roi, need=lambda x: x.f_need, fair=lambda x: x.f_fair, payout=lambda x: 1 - x.payout, stake=1.)


def leans(which):
    """{lean: every bet on it that isn't a fake quote}, week = weeks since the data starts."""
    d = fade_prices(raw(which))
    d = d[((d.price - d.us_ask30).abs() <= .05 + 1e-9) & (d.hours_before >= .25) & (d.known <= d.ts)].copy()
    d["need"] = d.us_ask30 + FEE * d.us_ask30 * (1 - d.us_ask30)
    d["roi"], d["fair"] = d.payout / d.need - 1, (d.us_ask30 + d.clv_c.astype(float) / 100) / d.need - 1
    d["week"], d["stake"] = (d.ts - d.ts.min()) // (7 * DAY), 1.
    return {k: b for k, b in d.groupby("sector")}


def prices(d):
    """(bets that pass the US price gate, bets up to 2c over the trader's price)."""
    d = fade_prices(d)
    d["ask"], d["clv_c"] = d.us_ask30, d.clv_c.astype(float)
    d["sport"], d["mt"] = d.title.str.split().str[0], d.title.str.split().str[1]
    d["sm"] = d.sport + " " + d.mt
    d["roi"], d["roi60"] = E.copy_roi(d.ask, d.payout), E.copy_roi(d.us_ask60, d.payout)
    d["need"] = d.ask + FEE * d.ask * (1 - d.ask)
    d["fair"] = E.copy_roi(d.ask, d.ask + d.clv_c / 100)
    d["settled"] = d.ts + d.hours_before.clip(lower=0) * 3600 + 4 * 3600
    over = d.ask - d.price
    ok = E.gate(d)
    return d[ok].reset_index(drop=True), d[~ok & (over > 0) & (over <= .02 + 1e-9)].assign(over=over).reset_index(drop=True)


class Week:
    """One Monday: the bets of the next 7 days (b) and stats of copies settled before it, computed once per look-back."""
    def __init__(s, e, extra, t0):
        s.t0, s.e, s.memo = t0, e, {}
        s.b = e[(e.ts >= t0) & (e.ts < t0 + 7 * DAY) & (e.known <= e.ts)]
        s.x = extra[(extra.ts >= t0) & (extra.ts < t0 + 7 * DAY) & (extra.known <= extra.ts)]
        s.late, s.fav = (s.b.hours_before >= .25).values, (s.b.sector == "nba ml fav").values

    def _m(s, key, f):
        if key not in s.memo: s.memo[key] = f()
        return s.memo[key]

    def past(s, look):
        return s._m(("p", look), lambda: s.e[(s.e.settled < s.t0) & (s.e.ts >= s.t0 - look * DAY) & (s.e.known <= s.t0)])

    def stats(s, look, by="trader"):
        return s._m(("s", look, str(by)), lambda: E.trailing_stats(s.past(look), by))

    def top(s, n, ret, k=None, look=60, by="trader", rank="shrunk", **kw):
        return E.bar(n, ret, top=k, rank=rank, **kw)(s.stats(look, by))

    def has(s, idx, by="trader"):
        return s.b.trader.isin(idx).values if by == "trader" else pd.MultiIndex.from_frame(s.b[by]).isin(idx)


def per_group(w, k, by=PAIR, floor=0., look=120):
    s = w.stats(look, by)
    s = s[(s.n >= 50) & (s.ret > .05) & (s.shrunk >= floor)].sort_values("shrunk", ascending=False)
    return s.groupby(level=1).head(k).index


def clustered_t(w, look=60):
    """Trader profit over its spread when each game counts once, 50+ copies."""
    p = w.past(look)
    g = p.groupby(["trader", "event"]).roi.sum()
    s = p.groupby("trader").size()
    t = g.groupby(level=0).sum() / np.sqrt((g ** 2).groupby(level=0).sum())
    return t[s >= 50]


def green_weeks(w):
    p = w.past(45)
    wk = p.groupby(["trader", ((w.t0 - p.ts) // (7 * DAY))]).roi.sum()
    s = w.stats(45)
    g = (wk > 0).groupby(level=0).mean()
    return s.index[(s.n >= 10) & (s.ret > .03) & (g.reindex(s.index) >= .7)]


HIST = {}


def last_k(w, mask, col, k, below):
    """mask, minus bets made while the trader's last k settled copies average below `below`."""
    if (id(w.e), col) not in HIST:
        HIST[id(w.e), col] = {t: (g.settled.values, np.r_[0, g[col].cumsum().values]) for t, g in w.e[w.e[col].notna()].sort_values("settled").groupby("trader")}
    keep = mask.copy()
    for t, g in w.b[mask].groupby("trader"):
        done, cs = HIST[id(w.e), col].get(t, (np.empty(0), np.zeros(1)))
        j = np.searchsorted(done, g.ts.values)
        keep[w.b.index.get_indexer(g.index)] = np.where(j >= k, (cs[j] - cs[np.maximum(j - k, 0)]) / k, np.inf) >= below
    return keep


def bad_market(w):
    s = w.stats(120, SM)
    return w.has(s.index[(s.n >= 50) & (s.ret < -.10)], SM)


def losing_pool_market(w):
    p = w.past(180)
    x = (p.payout - p.ask).groupby(p.sector).agg(["sum", "size"])
    return w.b.sector.map(x["sum"] / (x["size"] + 500)).fillna(0).lt(-.02).values


def sport_skill(w):
    a, s = w.stats(60), w.stats(60, PAIR)
    own = w.b.trader.map(a.shrunk).fillna(0).values
    s = s.reindex(pd.MultiIndex.from_frame(w.b[PAIR])).fillna(0)
    return ((s.n * s.ret).values + 100 * own) / (s.n.values + 100) > .05


def agreed(w, idx):
    """Another picked trader already holds the same outcome (same game, bet type and result) from an earlier bet."""
    pool = w.e[(w.e.ts >= w.t0 - 14 * DAY) & (w.e.ts < w.t0 + 7 * DAY) & w.e.trader.isin(idx)]
    first = pool.groupby(["event", "title", "payout", "trader"]).ts.min().reset_index()
    m = w.b.reset_index().merge(first, on=["event", "title", "payout"], suffixes=("", "_o"))
    return w.b.index.isin(m[(m.trader_o != m.trader) & (m.ts_o < m.ts)]["index"])


def value_model(w, lam=100., rounds=30):
    """Ridge of return on trader, sport, bet type and price band, fitted by backfitting on 120 days (the first code was not saved)."""
    p = w.past(120)
    if len(p) < 1000: return np.zeros(len(w.b), bool)
    cols = [lambda d: d.trader, lambda d: d.sport, lambda d: d.mt, lambda d: (d.ask * 10).astype(int)]
    codes = [pd.factorize(c(p)) for c in cols]
    mu, eff = p.roi.mean(), [np.zeros(len(u)) for _, u in codes]
    r = p.roi.values - mu
    for _ in range(rounds):
        for i, (c, u) in enumerate(codes):
            r = r + eff[i][c]
            eff[i] = np.bincount(c, r, len(u)) / (np.bincount(c, minlength=len(u)) + lam)
            r = r - eff[i][c]
    return mu + sum(c(w.b).map(dict(zip(u, x))).fillna(0).values for c, (_, u), x in zip(cols, codes, eff)) > .05


def last_week_lost(w):
    p = w.past(14)
    p = p[p.ts >= w.t0 - 7 * DAY].groupby("trader").roi.sum()
    return w.b.trader.map(p).fillna(0).values < 0


def rules():
    """{id: (family, what, main set only, one bet a game, f(week) -> mask or (mask, stake))}"""
    R = {}
    def add(id, fam, what, f, main=False, once=False): R[id] = (fam, what, main, once, f)
    L5, LA = (lambda w: w.has(w.top(50, .1, 5))), (lambda w: w.has(w.top(50, .1)))
    F = "Whole traders by past profit"
    add("everyone", F, "Copy every trader", lambda w: w.late)
    for n, r in ((30, .04), (50, .04), (50, 0.), (30, .1), (50, .2)):
        add(f"bar_{n}_{r * 100:.0f}", F, f"{n}+ copies, return > {r:.0%}", lambda w, n=n, r=r: w.has(w.top(n, r)) & w.late)
    add("live_50_10", F, "50+ copies, return > 10%, everyone who passes", lambda w: LA(w) & w.late)
    add("ret_30", F, "Old scout: return > 30% on 10+ copies", lambda w: w.has(w.top(10, .3)) & w.late)
    for d in (30, 90, 120):
        add(f"live_look{d}", F, f"Same bar on a {d}-day record", lambda w, d=d: w.has(w.top(50, .1, look=d)) & w.late)
    for k in (3, 5, 8, 10, 12, 15, 20):
        add(f"live_top{k}_shrunk", F, f"Top {k} traders on 60 days" + (" (live until Dec 23)" if k == 5 else ""), lambda w, k=k: w.has(w.top(50, .1, k)) & w.late)
    for k in (5, 12): add(f"live_top{k}_ret", F, f"Top {k} by raw return", lambda w, k=k: w.has(w.top(50, .1, k, rank="ret")) & w.late)
    add("live_top5_n", F, "Top 5 by most copies", lambda w: w.has(w.top(50, .1, 5, rank="n")) & w.late)
    add("live_100", F, "Top 5, 100+ copies", lambda w: w.has(w.top(100, .1, 5)) & w.late)
    add("consistent_45d", F, "70%+ green weeks and > 3% over 45 days", lambda w: w.has(green_weeks(w)) & w.late)
    add("skill_vs_luck", F, "Top 5 least likely to be lucky", lambda w: w.has(clustered_t(w).nlargest(5).index) & w.late)
    add("copy_sport_skill", F, "Top 10 traders, only sports where they beat 5%", lambda w: w.has(w.top(50, .1, 10)) & sport_skill(w) & w.late)
    add("copy_value_model", F, "Model predicts each copy's return, bet over +5% (rebuilt)", lambda w: value_model(w) & w.late)
    F = "Trader + sport pairs"
    nofav = lambda w: w.late & ~w.fav
    for k in (5, 10): add(f"slices_top{k}", F, f"Top {k} pairs on 60 days, 30+ copies, > 10%", lambda w, k=k: w.has(w.top(30, .1, k, by=PAIR), PAIR) & w.late)
    P5 = lambda w, k=5: w.has(w.top(50, .05, k, 120, PAIR), PAIR) & nofav(w)
    add("pairs_usgate", F, "Top 5 pairs on 120 days (live now)", P5, once=True)
    add("pairs_top10", F, "Top 10 pairs on 120 days", lambda w: P5(w, 10), once=True)
    add("pairs_agree", F, "Top 5 traders, only in their top-10 pairs", lambda w: L5(w) & w.has(w.top(30, .1, 10, by=PAIR), PAIR) & nofav(w), once=True)
    def recent(w):
        p = w.past(21).groupby(PAIR).size()
        s = w.stats(120, PAIR)
        s = s[s.index.isin(p.index[p >= 5])]
        return w.has(E.bar(50, .05, top=5, rank="shrunk")(s), PAIR) & nofav(w)
    add("pick_recency", F, "Top 5 pairs with 5+ bets in the last 21 days", recent, once=True)
    add("both_rules", F, "Top 5 pairs plus best 5 per sport", lambda w: P5(w) | w.has(per_group(w, 5, floor=.1), PAIR) & nofav(w), once=True)
    add("loss_limits_pause", F, "Top 5 pairs, paused while their last 50 lose", lambda w: last_k(w, P5(w), "roi", 50, 0.), once=True)
    F = "Best per sport or bet type"
    for k in (1, 2, 3, 5, 10): add(f"pairs_per_sport_{k}", F, f"Best {k} per sport", lambda w, k=k: w.has(per_group(w, k), PAIR) & nofav(w), once=True)
    for k in (2, 3, 5): add(f"sport_gate_{k}", F, f"Best {k} per sport, weak sports skipped" + (" (paper: sports_usgate)" if k == 5 else ""), lambda w, k=k: w.has(per_group(w, k, floor=.1), PAIR) & nofav(w), once=True)
    for k in (2, 3, 5): add(f"bet_type_{k}", F, f"Best {k} per sport and bet type", lambda w, k=k: w.has(per_group(w, k, SM, .1), SM) & nofav(w), once=True)
    for k in (2, 3, 5): add(f"sector_leans_{k}", F, f"Best {k} per lean (such as NBA unders)", lambda w, k=k: w.has(per_group(w, k, ["trader", "sector"], .1), ["trader", "sector"]) & nofav(w), once=True)
    add("slices_mtype", F, "Top 10 trader + bet type", lambda w: w.has(w.top(30, .1, 10, by=["trader", "mt"]), ["trader", "mt"]) & w.late)
    add("top5_strong_sports", F, "Top 5 traders, only sports where they are ahead", lambda w: L5(w) & w.has(w.top(20, 0., by=PAIR), PAIR) & w.late)
    add("copy_sector_bias", F, "Top 5 traders, skipping markets the pool loses", lambda w: L5(w) & ~losing_pool_market(w) & w.late)
    F = "Closing price"
    add("clv_2c", F, "Beat the close by > 2c on 10+ copies (clv_usgate)", lambda w: w.has(w.top(10, -9, clv=2)) & w.late, main=True)
    add("bar_30_4_clv0", F, "30+ copies, > 4%, not losing to the close", lambda w: w.has(w.top(30, .04, clv=0)) & w.late, main=True)
    add("millionaires_like", F, "Millionaires rule without the $250k filter", lambda w: w.has(w.top(30, .03, clv=0)) & w.late, main=True)
    add("net_clv_1c", F, "Beat the close by 1c after the fee, 10+ copies", lambda w: w.has(w.top(10, 0., net_clv=1)) & w.late, main=True)
    add("slice_filter", F, "Traders who pass, minus sports where they lose to the close", lambda w: LA(w) & w.has(w.top(0, -9, by=PAIR, clv=0), PAIR) & w.late, main=True)
    add("clv_bench", F, "Top 5, benched while their last 15 lose to the close", lambda w: last_k(w, L5(w) & w.late, "clv_c", 15, 0.), main=True)
    add("clv_pairs_top5", F, "Top 5 pairs by closing-price gain", lambda w: w.has(w.top(50, -9, 5, 120, PAIR, "clv", net_clv=0), PAIR) & w.late, main=True, once=True)
    add("clv_pairs_all", F, "Every pair that beats the close after the fee", lambda w: w.has(w.top(50, -9, None, 120, PAIR, net_clv=0), PAIR) & w.late, main=True, once=True)
    F = "Pauses and caps"
    add("live_pause50_0", F, "Pause a trader while their last 50 lose", lambda w: last_k(w, LA(w) & w.late, "roi", 50, 0.))
    add("live_pause50_m5", F, "Pause while their last 50 are below -5%", lambda w: last_k(w, LA(w) & w.late, "roi", 50, -.05))
    add("losing_market_cut", F, "Cut a trader's bet type after 50+ bets below -10%", lambda w: LA(w) & ~bad_market(w) & w.late)
    add("per_game_cap", F, "Top 5 traders, one bet a game", lambda w: L5(w) & w.late, once=True)
    F = "Price and timing"
    add("live_no_skip15", F, "Without the 15-minute skip", LA)
    add("live_skip60", F, "Skip the last 60 minutes", lambda w: LA(w) & (w.b.hours_before >= 1).values)
    add("live_50_65c", F, "Only 50-65c prices", lambda w: LA(w) & w.late & w.b.price.between(.5, .65).values)
    add("time_cap_48h", F, "Skip bets 48h+ before the game", lambda w: LA(w) & w.late & (w.b.hours_before < 48).values)
    add("timing_window", F, "Only 3-24h before the game", lambda w: LA(w) & w.b.hours_before.between(3, 24).values)
    for c in (.5, 1, 2): add(f"price_cushion_{c}", F, f"Only when the US price is {c}c+ cheaper", lambda w, c=c: LA(w) & w.late & (w.b.price - w.b.ask >= c / 100 - 1e-9).values, main=True)
    add("live_delay60", F, "Copy 60s after the trader", "delay60", main=True)
    for c in (1, 2): add(f"us_gate_tolerance_{c}c", F, f"Also pay up to {c}c more than the trader", f"over{c}", main=True)
    F = "Whole markets"
    add("sector_nba_ml_dog", F, "Every NBA moneyline underdog copy", lambda w: w.late & (w.b.sector == "nba ml dog").values, once=True)
    add("nba_ml_fav", F, "Every NBA moneyline favourite copy (switched off)", lambda w: w.late & w.fav, once=True)
    F = "Bet sizing"
    add("due_hot_hand", F, "Top 5, 1.5x after a losing week", lambda w: (L5(w) & w.late, np.where(last_week_lost(w), 1.5, 1.)))
    add("kelly_sizing", F, "Top 5, Kelly stake from their record", lambda w: (L5(w) & w.late, w.b.trader.map(w.stats(60).shrunk).fillna(0).values / (1 / w.b.need.values - 1)))
    add("consensus_sizing", F, "Top 5, double when another trader who passes agrees", lambda w: (L5(w) & w.late, 1. + agreed(w, w.top(50, .1))))
    add("agreement_bets", F, "Top 5, only when another trader who passes agrees", lambda w: L5(w) & w.late & agreed(w, w.top(50, .1)))
    return R


def named():
    """Fixed lists of traders, chosen by hand in Nov-Dec 2026 after seeing their results, so even these numbers flatter them."""
    e, x = prices(E.drop_postponed(pd.read_csv(NAMED)))
    both, HRH = pd.concat([e, x]), ["0x52685279"]
    month = ["0xeb22f473", "0xeecca68c", "0xd24b9555", "0x23d81ba9", "0x76eca410", "0xe2349595", "0x6139c42e"]
    early = ["0x970998da", "0xf6474516", "0xeecca68c", "0x3f2c106c", "0xb7271c11", "0xc0f89d4e", "0xecc1a819"]
    take = HRH + ["0x6d3c5bd1", "0xd38b71f3", "0x52b7fc8a", "0xc0f89d4e"]
    late = lambda d: d[d.hours_before >= .25]
    of = lambda d, w: d[d.trader.isin(w)]
    out = {"hrh_usgate": ("HomeRunHazard, US price at or below theirs, paused after hot weeks", of(e, HRH).query("hot == 0")),
           "hrh_no_pause": ("HomeRunHazard, US price at or below theirs, no pause", of(e, HRH)),
           "hrh_filtered": ("HomeRunHazard, paying up to 2c more, paused after hot weeks", of(both, HRH).query("hot == 0")),
           "hrh_hot_week": ("HomeRunHazard, only the bets the hot-week pause skips", of(e, HRH).query("hot == 1")),
           "takentrades": ("Five kept traders (VeryLucky888, primm, SimpleTony, lukibazdonauki754, HomeRunHazard)", late(of(e, take))),
           "verylucky888": ("VeryLucky888 alone", late(of(e, take[1:2]))), "primm": ("primm alone", late(of(e, take[2:3]))),
           "monthly_board": ("Seven monthly-leaderboard traders, up to 2c more", of(both, month)),
           "early_birds": ("Seven early bettors, 12h+ before the game, up to 2c more", of(both, early).query("hours_before >= 12"))}
    return {k: (w, b.assign(week=pd.factorize(b.ts // (7 * DAY), sort=True)[0], stake=1.)) for k, (w, b) in out.items()}


KEEP = ["ts", "event", "trader", "sport", "payout", "need", "roi", "fair", "f_need", "f_roi", "f_fair"]


def one_week(a):
    k, i = a
    e, x, weeks = DATA[k]
    w, out = Week(e, x, int(weeks[i].timestamp())), []
    for name, (_, _, main, _, f) in rules().items():
        if main and k != "main": continue
        if isinstance(f, str):   # who = everyone who passes, as when these were first tested
            idx = w.top(50, .1)
            b = w.b[w.has(idx) & w.late]
            if f == "delay60": b = b.assign(roi=b.roi60, need=b.us_ask60 + FEE * b.us_ask60 * (1 - b.us_ask60), fair=np.nan)[b.us_ask60.notna()]
            else: b = w.x[w.x.trader.isin(idx) & (w.x.hours_before >= .25) & (w.x.over <= int(f[4:]) / 100 + 1e-9)]   # the extra bets only
            m, st = np.ones(len(b), bool), None
        else:
            r = f(w)
            m, st = r if isinstance(r, tuple) else (r, None)
            b = w.b
        out.append((name, b[m][KEEP].assign(week=i, stake=1. if st is None else st[m])))
    return k, out


def score(b, nw, once=False):
    """One row of results. nw = weeks in the data."""
    b = b.sort_values("ts", kind="stable")
    if once: b = b.drop_duplicates("event")
    b = b[b.stake > 0]
    if not len(b): return dict(bets=0)
    s = b.stake / b.stake.mean()
    wk = np.array([np.bincount(b.week, s * b.roi, nw), np.bincount(b.week, s, nw)]).T
    d = wk[np.random.default_rng(1).integers(0, nw, (4000, nw))].sum(1)
    lo, hi = np.percentile(d[d[:, 1] > 0, 0] / d[d[:, 1] > 0, 1], [5, 95]) * 100
    h, f = nw // 2, b.fair.notna()
    half = lambda x: x[:, 0].sum() / x[:, 1].sum() * 100 if x[:, 1].sum() else np.nan
    return dict(bets=len(b), won=b.payout.mean() * 100, needed=b.need.mean() * 100, roi=half(wk), lo=lo, hi=hi, first_half=half(wk[:h]),
                second_half=half(wk[h:]), close_roi=(s * b.fair)[f].sum() / s[f].sum() * 100 if f.any() else np.nan)


def verdict(a, b):
    """a = main set, b = older set or None."""
    if a["bets"] < 300: return "too few bets"
    if ok(a) and a["close_roi"] > 0: return "passes main set only" if b is None else "PASS" if ok(b) else "fail"
    return "fail"


def ok(r):
    return r["bets"] >= 300 and r["lo"] > 0 and r["won"] > r["needed"]


def save(new):
    """Write each retest into its row of strategies.csv, adding the row if it is missing. Other rows stay as they are."""
    t = pd.read_csv(OUT, dtype=str, keep_default_na=False).set_index("id") if os.path.exists(OUT) else pd.DataFrame(columns=COLS).set_index("id")
    t = t.reindex(columns=COLS[1:], fill_value="")
    f = lambda x: "" if x is None or pd.isna(x) else f"{x:+.1f}%"
    passed = faded_ok = 0
    for id, (fam, what, a, b, fa, fb) in new.items():
        res, fres = verdict(a, b), verdict(fa, fb)
        passed, faded_ok = passed + (res == "PASS"), faded_ok + (fres == "PASS")
        won = {k: f"{a[k]:.1f}%" if k in a else "" for k in ("won", "needed")}
        t.loc[id] = pd.Series({"strategy": what, "type": ("" if fam == "Leans" else "Copy: ") + fam, "retested": "yes", "retested_on": pd.Timestamp.now().date().isoformat(), "result": res,
                               "roi": f(a.get("roi")), "roi_low": f(a.get("lo")), "roi_high": f(a.get("hi")), "bets": str(a["bets"]), **won,
                               "roi_by_closing_price": f(a.get("close_roi")), "roi_older_data": f(b.get("roi")) if b else "", "bets_older_data": str(b["bets"]) if b else "",
                               "note": t.note[id] if id in t.index else "" if b else "Main 13 months only: " + ("no older data for these traders" if fam.startswith("Hand") else "needs US or closing prices"),
                               "fade": fres, "fade_roi": f(fa.get("roi")), "fade_low": f(fa.get("lo")), "fade_high": f(fa.get("hi")), "fade_bets": str(fa["bets"]), "fade_by_closing_price": f(fa.get("close_roi")),
                               "fade_roi_older": f(fb.get("roi")) if fb else "", "fade_low_older": f(fb.get("lo")) if fb else "", "fade_note": ""})
    t.reset_index().to_csv(OUT, index=False)
    print(len(new), "retested,", passed, "pass,", faded_ok, "pass as a fade")


GAP = gaps() if __name__ == "__main__" else {"all": .01}
if __name__ == "__main__":
    DATA = {k: (*data(k), None) for k in SETS}
    DATA = {k: (e, x, E.weeks_for(e)) for k, (e, x, _) in DATA.items()}
    jobs = [(k, i) for k in SETS for i in range(len(DATA[k][2]))]
    got = {}
    with ProcessPoolExecutor(4) as ex:
        for k, out in ex.map(one_week, jobs, chunksize=4):
            for id, b in out: got.setdefault((k, id), []).append(b)
    n = {k: len(DATA[k][2]) for k in SETS}
    new = {}
    for id, (fam, what, main, once, _) in rules().items():
        bs = [pd.concat(got[k, id]) if (k, id) in got else None for k in SETS]
        new[id] = (fam, what, *(None if b is None else score(b, n[k], once) for k, b in zip(SETS, bs)), *(None if b is None else score(faded(b), n[k], True) for k, b in zip(SETS, bs)))
    for id, (what, b) in named().items():
        new[id] = ("Hand-picked traders", what, score(b, b.week.max() + 1), None, score(faded(b), b.week.max() + 1, True), None)
    L = {k: leans(k) for k in SETS}
    nw = {k: max(b.week.max() for b in v.values()) + 1 for k, v in L.items()}
    for lean, b in L["main"].items():
        if b.event.nunique() < 300: continue
        o = L["older"].get(lean)
        o = None if o is None or o.event.nunique() < 300 else o
        new["lean_" + lean.replace(" ", "_")] = ("Leans", "Every " + lean + " bet any trader made", *(None if x is None else score(g(x), nw[k], True) for g in (lambda x: x, faded) for k, x in zip(SETS, (b, o))))
    save(new)
