"""Do sportsbook odds, our model or both, weighted by past results, beat real Polymarket US prices? CBB 2026-27 full-game spreads and totals.
A. weights: fair value = Polymarket's number + a weight on each source's gap to it. Weights are refit every week on earlier games only.
   12h and 6h before tip the sources are the sportsbook opener and the v3 model. At tip the sportsbook close is added.
B. lag: at the same minute, bet Polymarket US when it is off the average sportsbook line (data/odds/cbb, saved since Dec 2026).
One bet per game, market and hour: the rung nearest 50c, at the price to BUY plus the fee, when expected profit is EDGE or more.
Pass bar, set before testing: +2c a bet or better, t of 2 or more, 100+ bets, and positive in both halves.
Usage: python models/cbb/tests/book_weights.py"""
import glob, sys
import numpy as np, pandas as pd
sys.path[:0] = ["models/cbb/tests", "models/cbb"]
import cbb_us as C, pm_cbb

KINDS, START = ["full_game_spread", "full_game_total"], "2026-11-16"   # first two weeks only train the weights


def fit(gaps, miss):
    """Weight on each source's gap (columns) that best explained how far results landed from Polymarket's number."""
    return np.linalg.lstsq(gaps, miss, rcond=None)[0]


def bets(x, fair):
    s = C.score(x.assign(fair=fair), "fair", 1)
    s = s[s.ev >= C.EDGE]
    return s.assign(pnl=100 * s.hit - s.cost)


def line(name, h, b, n):
    b = b.sort_values("tip")
    a, z = b.pnl[:len(b) // 2], b.pnl[len(b) // 2:]
    se = b.pnl.std() / max(len(b), 1) ** .5
    return dict(test=name, h=h, games=n, bets=len(b), cents=round(b.pnl.mean(), 1), t=round(b.pnl.mean() / se, 1) if len(b) > 1 else np.nan,
                half1=round(a.mean(), 1), half2=round(z.mean(), 1), moved=round(b.moved.mean(), 2))


def walk(x, cols):
    """Fair value from weights learned on earlier weeks. Also returns the last week's weights."""
    fair, w = pd.Series(np.nan, x.index), None
    wk = pd.to_datetime(x.tip, utc=True).dt.tz_localize(None).dt.to_period("W").astype(str)
    for k in sorted(wk[x.tip >= START].unique()):
        a, b = wk < k, wk == k
        w = fit(x.loc[a, cols].sub(x.mkt[a], axis=0).to_numpy(), (x.res - x.mkt)[a].to_numpy())
        fair[b] = x.mkt[b] + x.loc[b, cols].sub(x.mkt[b], axis=0).to_numpy() @ w
    return fair, dict(zip(cols, w.round(2)))


def book_lines(ev, h):
    """Average sportsbook margin for team1 and total, h hours before tip, from each book's last change at or before then."""
    o = pd.concat([pd.read_csv(f) for f in sorted(glob.glob("data/odds/cbb/*.csv.gz"))])
    o = o[(o.book != 30) & o.market.isin(["spread", "total"]) & o.side.isin(["home", "over"])]
    o = o[pd.to_datetime(o.t, utc=True) <= pd.to_datetime(o.tip, utc=True) - pd.Timedelta(hours=h)]
    o = o.sort_values("t").groupby(["game", "home", "away", "tip", "market", "book"]).line.last().unstack("book")
    o = o.drop(columns=15).mean(axis=1).fillna(o[15]).unstack("market").reset_index()   # 15 (their average) only where single books are gone
    g = o[["game", "tip", "home", "away"]].rename(columns={"home": "team", "away": "other"})
    o["event_id"] = pm_cbb.match(g).event_id.to_numpy()
    o = o.dropna(subset=["event_id"]).drop_duplicates("event_id").set_index("event_id")
    return -ev.sign * ev.event_id.map(o.spread), ev.event_id.map(o.total)


if __name__ == "__main__":
    d = C.load("data/cbb/preds_v3_2027.csv.gz")
    d = d[d.type.isin(KINDS)]
    ev = d.drop_duplicates("event")[["event", "tip", "team1", "team2", "m"]].rename(columns={"team1": "team", "team2": "other"})
    g = pd.read_csv("data/cbb/espn_games_2027.csv.gz", dtype={"event_id": str})
    ev = pm_cbb.match(ev, g.assign(home_name=g.home, away_name=g.away)).dropna(subset=["event_id"])
    ev["sign"] = np.where(ev.team_is_home.astype(bool), 1, -1)
    L = pd.read_csv("data/cbb/lines_2027.csv.gz", dtype={"event_id": str}).drop_duplicates("event_id").set_index("event_id")
    for c in ("open", "close"):
        ev[c + "_m"], ev[c + "_t"] = -ev.sign * ev.event_id.map(L[c + "_spread"]), ev.event_id.map(L[c + "_total"])
    print("check, close vs result:", ev[["close_m", "m"]].corr().iloc[0, 1].round(2))
    end = C.main_lines(d, 0).set_index(["event", "type"]).mkt
    out, weights = [], []

    def at(h, cols):
        """Polymarket's number h hours out, with each source's number for the same market."""
        x = C.main_lines(d, h).merge(ev.drop(columns=["tip", "team", "other", "m"]), on="event")
        sp = x.type == KINDS[0]
        x["res"], x["model"] = np.where(sp, x.m, x.t), np.where(sp, x.pm, x.pt)
        for c in cols:
            x[c] = np.where(sp, x[c + "_m"], x[c + "_t"])
        x["end"] = [end.get(i, np.nan) for i in zip(x.event, x.type)]
        return x

    def moved(b, fair):
        return b.assign(moved=np.sign(fair[b.index] - b.mkt) * (b.end - b.mkt))

    for h, books in ((12, ["open"]), (6, ["open"]), (0, ["open", "close"])):
        x = at(h, books)
        cols = books + ["model"]
        x = x.dropna(subset=cols).reset_index(drop=True)
        for kind in KINDS:
            z = x[x.type == kind]
            test = z[z.tip >= START]
            fairs = {c: z[c] for c in cols} | {"equal": z[cols].mean(axis=1)}
            fairs["learned"], w = walk(z, cols)
            weights.append((kind[10:], h, w))
            for name, f in fairs.items():
                out.append(line(f"{kind[10:]} {name}", h, moved(bets(test, f[test.index]), f), len(test)))
    for h in (12, 6, 3, 1, 0.5, 0):
        ev["book_m"], ev["book_t"] = book_lines(ev, h)
        x = at(h, ["book"]).dropna(subset=["book"]).reset_index(drop=True)
        out.append(line("lag, live sportsbook average", h, moved(bets(x, x.book), x.book), x.event.nunique()))
    print(pd.DataFrame(out).to_string(index=False))
    print(*weights, sep="\n")
