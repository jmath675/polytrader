"""CBB spreads from season-to-date team stats: how far will the final margin land from the line? Paper only, places nothing.
Same inputs as models/nba/shooting.py (shooting, pace, turnovers, rebounding, points per possession, for and against, next to that season's average),
and how far each team has landed from past closing lines. Only games finished two or more days earlier, both teams with 5+ games.
Usage: python models/cbb/stats_spread.py test -> each season from 2013 predicted from earlier ones, against the opening and closing line
       python models/cbb/stats_spread.py fit  -> refits on 2008-2026 and rewrites MODEL; that starts a new test
       python models/cbb/stats_spread.py live -> data/cbb/stat_picks.csv (cbb-lines.yml), totals in stat_picks_summary.csv"""
import importlib.util, json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, "models/cbb"); sys.path.append("models/nba")
import v4, shooting as X
sys.path.insert(0, "models/nfl")   # after the CBB imports: us_prices and predict must be the NFL ones

MODEL, PICKS, SUMMARY = "models/cbb/stats_spread.json", "data/cbb/stat_picks.csv", "data/cbb/stat_picks_summary.csv"
LEAST, RIDGE, SD, FEE = 5, 2000, 11.2, .0695   # games each team needs; ridge strength; points a final margin swings around the line
STATS = [c for c in X.OWN] + ["al_" + c for c in X.OWN if c != "pace"]
COLS = [f"{w}_{c}" for w in ("home", "away") for c in STATS + ["beat", "over"]] + ["spread", "total"]
RAW = {"field_goals": ("fgm", "fga", "FG"), "three_point_field_goals": ("fg3m", "fg3a", "3PT"), "free_throws": ("ftm", "fta", "FT")}
NAMES = {"open10": "First line seen, top 10%", "open20": "First line seen, top 20%", "open10_us": "Same top 10% picks at Polymarket US", "us10": "Polymarket US price, top 10%", "us10_limit": "The same with a limit order at the midpoint, no fee"}


# ---- the model ----
def boxes(season):
    """Team totals per game. From 2024 on they are added up from players, the only source that is there the next day."""
    if season < 2024:
        h = pd.read_csv("data/cbb/hist_team_box.csv.gz"); h = h[h.season == season]; d = h[["game_id", "team_id"]].copy()
        for k, (m, a, _) in RAW.items(): d[k + "_made"], d[k + "_attempted"] = h[m], h[a]
        d["offensive_rebounds"], d["defensive_rebounds"], d["turnovers"] = h.oreb, h.dreb, h.tov
    else:
        h = pd.read_csv(f"data/cbb/box_{season}.csv.gz", low_memory=False).drop_duplicates(["event_id", "athlete_id"]); num = lambda s: pd.to_numeric(s, errors="coerce").fillna(0)
        d = h[["event_id", "team_id"]].rename(columns={"event_id": "game_id"})
        for k, (_, _, c) in RAW.items(): d[k + "_made"], d[k + "_attempted"] = (num(h[c].astype(str).str.split("-").str[i]) for i in (0, 1))
        d["offensive_rebounds"], d["defensive_rebounds"], d["turnovers"] = num(h.OREB), num(h.DREB), num(h.TO)
    d["points"] = 2 * d.field_goals_made + d.three_point_field_goals_made + d.free_throws_made
    return d


def games(season):
    g = v4.load(season).drop_duplicates("event_id").rename(columns={"event_id": "game_id"})
    return g.assign(season=season, date=g.day.dt.tz_localize(None).astype("datetime64[ns]"))[["game_id", "season", "date", "home_id", "away_id", "home_score", "away_score"]]


def rows(season, up=None):
    """One row per game with inputs. up = games not played yet, else every finished one."""
    G = games(season); return against_line(G, v4.book_lines(season), X.inputs(G, boxes(season), (G if up is None else up).assign(line=0.), LEAST))


def against_line(G, l, x):
    """Adds beat and over: each team's average points past the closing spread and total so far, with 5 average games mixed in."""
    m = (G.home_score - G.away_score + G.game_id.map(l.close_spread)).clip(-30, 30).fillna(0); o = (G.home_score + G.away_score - G.game_id.map(l.close_total)).clip(-40, 40).fillna(0)
    t = pd.concat([pd.DataFrame({"team": G.home_id, "asof": G.date, "beat": m, "over": o}), pd.DataFrame({"team": G.away_id, "asof": G.date, "beat": -m, "over": o})]).sort_values("asof", kind="stable")
    t[["beat", "over"]] = t.groupby("team")[["beat", "over"]].cumsum(); t["k"] = t.groupby("team").cumcount() + 1; x = x.sort_values("asof")
    for w in ("home", "away"):
        x = pd.merge_asof(x, t.rename(columns={"team": w + "_id", "beat": w + "_beat", "over": w + "_over", "k": w + "_k"}), on="asof", by=w + "_id")
        for c in ("beat", "over"): x[f"{w}_{c}"] = (x[f"{w}_{c}"] / (x[w + "_k"] + 5)).fillna(0)
    return x


def history(seasons):
    out = []
    for s in seasons:
        l = v4.book_lines(s); r = rows(s)
        for c in ("open_spread", "close_spread", "open_total", "close_total"): r[c] = r.game_id.map(l[c])
        out.append(r)
    return pd.concat(out, ignore_index=True)


def lined(d, when):
    d = d.assign(spread=d[when + "_spread"], total=d[when + "_total"]).dropna(subset=["spread", "total"]); d = d[d.spread.abs() < 60]
    return d.assign(y=d.home_score - d.away_score + d.spread)


def fit(d):
    y = d.y.clip(-25, 25); mu, sd = d[COLS].mean(), d[COLS].std(); Z = ((d[COLS] - mu) / sd).to_numpy()
    return dict(mean=mu.tolist(), sd=sd.tolist(), w=np.linalg.solve(Z.T @ Z + RIDGE * np.eye(len(COLS)), Z.T @ (y - y.mean()).to_numpy()).tolist())


def score(M, d): return ((d[COLS] - M["mean"]) / M["sd"]).to_numpy() @ np.array(M["w"])   # points: above 0 = home covers


def walk(d, first=2012):
    return pd.concat([d[d.season == s].assign(p=score(fit(d[d.season < s]), d[d.season == s])) for s in sorted(d.season.unique()) if s >= first])


def cuts(w): return [float(w.p.abs().quantile(q)) for q in (.8, .9)]


def test(H):
    for when in ("open", "close"):
        w = walk(lined(H, when)); w = w[w.y != 0]
        for k, name in ((0, "top 20%"), (1, "top 10%")):
            z = pd.concat([w[(w.season == s) & (w.p.abs() >= cuts(w[w.season < s])[k])] for s in sorted(w.season.unique())[1:]]); ok = np.sign(z.p) == np.sign(z.y)
            print(f"{when} {name}: {ok.mean():.1%} of {len(ok)}", {int(s): f"{v.mean() * 100:.0f}/{len(v)}" for s, v in ok.groupby(z.season)})


# ---- paper log ----
FIELDS = ["seen_utc", "log", "tags", "event_id", "tip", "home", "away", "side", "line", "score", "price", "limit", "slug", "long", "status", "win", "pnl", "limit_filled", "limit_pnl"]
stamp = lambda t: f"{t:%Y-%m-%dT%H:%MZ}"
tagged = lambda s, c, a, b: f"{a}|{b}" if abs(s) >= c[1] else a if abs(s) >= c[0] else ""


def opens(M, up, now):
    """First sportsbook line we see for a game, 10+ hours before tip-off (later it is no longer an early line). price = what a win must beat at -110."""
    d = up[up.tip > now + pd.Timedelta(hours=10)].dropna(subset=["spread", "total"]); d = d.assign(p=score(M["open"], d))
    return [dict(seen_utc=stamp(now), log="open", tags=tagged(r.p, M["open"]["cuts"], "open20", "open10"), event_id=r.game_id, tip=stamp(r.tip), home=r.home, away=r.away, side="home" if r.p > 0 else "away",
                 line=r.spread if r.p > 0 else -r.spread, score=round(r.p, 2), price=round(110 / 210, 4), status="open") for r in d.itertuples()]


def ladder(ms, cents):
    """Full-game spread markets with real two-sided prices, nearest 50c first: line for the first team, bid and ask in dollars."""
    out = []
    for m in ms:
        b, a = cents(m.get("bestBidQuote")), cents(m.get("bestAskQuote"))
        if m["sportsMarketType"].endswith("team_full_game_spread") and not m.get("closed") and b and a and a - b < 10 and 25 <= (a + b) / 2 <= 75: out.append(dict(slug=m["slug"], line=float(m["line"]), mid=(a + b) / 200))
    return sorted(out, key=lambda r: (abs(r["mid"] - .5), r["slug"]))


def implied(rungs):
    """The first team's expected margin, from the three lines nearest 50c."""
    from statistics import NormalDist
    return float(np.mean([-r["line"] + SD * NormalDist().inv_cdf(r["mid"]) for r in rungs[:3]]))


def cost(book, long, cents, fill, dollars=15):
    """Price per $1 contract to buy $15 right now, fee included. None if there isn't enough for sale."""
    lv = [(cents(q["px"]), float(q["qty"])) for q in book.get("offers") or []] if long else [(100 - cents(q["px"]), float(q["qty"])) for q in book.get("bids") or []]
    c = fill([q for q in lv if q[0] > 0], dollars); return round(c / 100 + FEE * c / 100 * (1 - c / 100), 4) if c else None


def us(M, up, picks, now, seen):
    """3-15 hours before tip-off, once a game: score it again with Polymarket US's own line, and price that pick and our first-line pick."""
    soon = up[(up.tip > now + pd.Timedelta(hours=3)) & (up.tip < now + pd.Timedelta(hours=15)) & ~up.game_id.isin(seen) & up.total.notna()]
    if soon.empty: return []
    spec = importlib.util.spec_from_file_location("cbb_us", "models/cbb/us_prices.py"); U = importlib.util.module_from_spec(spec); spec.loader.exec_module(U); N = U.N
    from real_books import cents, fill
    import pm_cbb
    days = sorted({t.date() for t in (soon.tip - pd.Timedelta(hours=5))} | {t.date() for t in soon.tip}); ev = [e[0] for d in days for e in (N.get("events", slug=s).get("events") for s in U.slugs(d)) if e]
    ev = [(e, ladder(e.get("markets") or [], cents), next((m["gameStartTime"] for m in e.get("markets") or [] if m.get("gameStartTime")), None)) for e in ev]; ev = [x for x in ev if x[1] and x[2] and len(x[0].get("teams") or []) == 2]
    if not ev: return []
    m = pm_cbb.match(pd.DataFrame([dict(team=e["teams"][0]["name"], other=e["teams"][1]["name"], tip=t) for e, _, t in ev]), up.rename(columns={"game_id": "event_id"})[["event_id", "date", "home_name", "away_name"]].assign(date=up.tip.map(str)))   # against every game, so a near-miss name can't take another game's place
    g, out = soon.set_index("game_id"), []
    for (e, rungs, _), i, first_home in zip(ev, m.event_id, m.team_is_home):
        if i is None or pd.isna(i) or int(i) not in g.index or int(i) in {r["event_id"] for r in out}: continue
        i = int(i); r = g.loc[i]; sign = 1 if first_home else -1; s = float(score(M["close"], g.loc[[i]].assign(spread=-sign * implied(rungs)))[0]); top = rungs[0]; b = None
        for log, home, tags, val in (("us", s > 0, "us10" if abs(s) >= M["close"]["cuts"][1] else "", s), ("open_us", picks.get(i) == "home", "open10_us" if i in picks else None, s)):
            if tags is None: continue
            long = bool(home) == bool(first_home); mid = top["mid"] if long else 1 - top["mid"]
            if tags and b is None: b = N.get(f"markets/{top['slug']}/book").get("marketData") or {}
            c = cost(b, long, cents, fill) if tags else None
            out.append(dict(seen_utc=stamp(now), log=log, tags=tags, event_id=i, tip=stamp(r.tip), home=r.home, away=r.away, side="home" if home else "away", line=top["line"] if long else -top["line"], score=round(val, 2),
                            price=c, limit=np.floor(mid * 100 + 1e-6) / 100, slug=top["slug"], long=int(long), status="open"))
    return out


def touched(r):
    """Did our side go on sale at our limit price or lower between the pick and tip-off?"""
    import us_prices as N
    a, b = (int(pd.Timestamp(x).timestamp()) for x in (r.seen_utc, r.tip)); h = N.get("price-history", symbol=r.slug, fidelity=5, **{"timestamp.startTimestamp": a, "timestamp.endTimestamp": b}).get("history") or []
    p = [float(x["longPrice" if r.long else "shortPrice"]) for x in h if a < x["timestamp"] <= b and x.get("longPrice" if r.long else "shortPrice") is not None]
    return bool(p) and min(p) <= r.limit + 1e-9


def settle(L, margin, now, hit=touched):
    """margin = {event_id: final home margin}. pnl = profit per $1 contract. Not played within 5 days = void."""
    L = L.copy()
    for i, r in L[L.status == "open"].iterrows():
        if r.event_id not in margin:
            if pd.Timestamp(r.tip) < now - pd.Timedelta(days=5): L.loc[i, "status"] = "void"
            continue
        x = margin[r.event_id] * (1 if r.side == "home" else -1) + r.line; L.loc[i, "status"] = "void" if x == 0 else "settled"
        if x == 0: continue
        L.loc[i, "win"] = w = float(x > 0)
        if pd.notna(r.price): L.loc[i, "pnl"] = round(w - r.price, 4)
        if r.log == "us" and r.tags == "us10":
            f = hit(r); L.loc[i, "limit_filled"] = float(f)
            if f: L.loc[i, "limit_pnl"] = round(w - r.limit, 4)
    return L


def summary(L):
    out = []
    for k, n in NAMES.items():
        x = L[L.tags.fillna("").astype(str).str.split("|").map(lambda z: k.removesuffix("_limit") in z)]; lim = k.endswith("_limit"); pnl, price = ("limit_pnl", "limit") if lim else ("pnl", "price"); s = x[(x.status == "settled") & x[pnl].notna()]
        out.append(dict(test=k, name=n, settled=len(s), open=int((x.status == "open").sum()), no_fill=int((x.status == "settled").sum() - len(s)), won=round(s.win.mean(), 4), breakeven=round(s[price].mean(), 4), cents=round(100 * s[pnl].mean(), 2), checkpoint="300" if len(s) >= 300 else "100" if len(s) >= 100 else ""))
    return pd.DataFrame(out)


def live(days=3):
    now = pd.Timestamp.now(tz="UTC"); M = json.load(open(MODEL)); today = (now - pd.Timedelta(hours=10)).date()
    L = pd.read_csv(PICKS, dtype={"tags": str, "slug": str}) if os.path.exists(PICKS) else pd.DataFrame(columns=FIELDS); new = []
    up = pd.DataFrame([r for n in range(days) for r in v4.pull.espn_day(today + pd.Timedelta(days=n))])
    if len(up): up["tip"] = pd.to_datetime(up.date, utc=True); up = up[(up.status == "STATUS_SCHEDULED") & (up.tip > now)].drop_duplicates("event_id")
    if len(up):
        up["spread"] = [v4.home_line(x.details, x.home_abbr, x.away_abbr) for x in up.itertuples()]; up["total"] = pd.to_numeric(up.over_under, errors="coerce")
        up = up.astype({"event_id": int, "home_id": int, "away_id": int}).rename(columns={"event_id": "game_id"}).assign(season=v4.LIVE, date=(up.tip - pd.Timedelta(hours=10)).dt.tz_localize(None).dt.normalize().astype("datetime64[ns]"))
        x = rows(v4.LIVE, up.drop(columns=["spread", "total"])); x = x.drop(columns=["spread", "total"], errors="ignore").merge(up[["game_id", "spread", "total"]], on="game_id")
        new = opens(M, x[~x.game_id.isin(L.event_id[L.log == "open"])], now); first = [r for r in [*L[L.log == "open"].to_dict("records"), *new] if "open10" in str(r["tags"]).split("|")]
        try: new += us(M, x, {r["event_id"]: r["side"] for r in first}, now, set(L.event_id[L.log == "us"]))
        except Exception as e: print("Polymarket US failed, will retry:", repr(e)[:200])
    if new: L = pd.concat([L, pd.DataFrame(new)], ignore_index=True) if len(L) else pd.DataFrame(new)
    L = L.reindex(columns=FIELDS)
    if (L.status == "open").any(): f = games(v4.LIVE); L = settle(L, dict(zip(f.game_id, f.home_score - f.away_score)), now)
    L.to_csv(PICKS, index=False); s = summary(L); s.to_csv(SUMMARY, index=False)
    print(len(up), "games ahead,", len(new), "new rows"); print(s[["name", "settled", "open", "won", "cents"]].to_string(index=False))


if __name__ == "__main__":
    if "live" in sys.argv: live()
    elif "test" in sys.argv: test(history(range(2008, v4.LIVE + 1)))
    elif "fit" in sys.argv:
        H = history(range(2008, 2027)); out = {}
        for when in ("open", "close"): d = lined(H, when); out[when] = fit(d) | dict(cuts=cuts(walk(d)))
        json.dump(out, open(MODEL, "w")); print({k: v["cuts"] for k, v in out.items()}, "saved", MODEL)
