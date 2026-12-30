"""Paper logs for the NBA model (alternating.py). No real orders. Every 15 minutes (nba-paper workflow) -> state/nba_paper.csv, totals in state/nba_paper_summary.csv.
Rules frozen Dec 28, 2026, judged on return at 100 and 300 settled bets each:
  totals      the first time a sportsbook posts a game's over/under: model (no lineup news) 5+ points off the books' median line   tags 2, and 1 if 7.7+
  books       8-50 minutes before tip-off, player props at the best of 6 sportsbooks: model and book odds blended
              tag 3: 5%+ expected return and 54.8%+ sure. Tag 4: 3%+ expected return, price within 2% of the books' average (drops outdated prices)
  polymarket  same time, Polymarket US props: model 60%+ sure and 5c+ over the ask and fee, priced at what $15 costs in the real order book   tag 5
  shooting    added Dec 30, 2026: at the same first posting, shooting.py's most confident 20% of over/unders, at the sportsbooks' best line   tag 6, and 7 if in the top 10%
  shooting_us the same picks the first time Polymarket US lists the game's total: the line nearest 50c, priced at what $15 costs after the fee   tag 8
Tags 1 and 2, 3 and 4, and 6 to 8, share bets: they are not separate evidence. A row with status pass = game checked, nothing to bet.
Usage: python models/nba/paper.py [freeze]   (freeze refits on even seasons and rewrites data/nba/paper_model.json.gz; that starts a new test)"""
import datetime as dt, gzip, json, os, sys, time
import numpy as np, pandas as pd
sys.path.insert(0, "models/nba")
import alternating as A, history as H, shooting as X

LOG, SUMMARY, MODEL = "state/nba_paper.csv", "state/nba_paper_summary.csv", "data/nba/paper_model.json.gz"
FIELDS = ["placed_utc", "log", "tags", "game_id", "date", "tip", "hours", "game", "athlete_id", "player", "stat", "side", "line", "book", "slug", "prob", "fair", "dec", "opener", "lineup", "status", "win", "pnl"]
NAMES = {"1": "Totals 7.7+ off opener", "2": "Totals 5+ off opener", "3": "Props blend, 54.8%+ sure", "4": "Props blend, outlier prices removed", "5": "Polymarket props, 60%+ sure", "6": "Shooting totals at opener, top 20%", "7": "Shooting totals at opener, top 10%", "8": "Shooting totals, Polymarket US, top 20%"}
BOARD = "https://api.actionnetwork.com/web/v2/scoreboard/nba?bookIds=15,30,49,68,69,71,75,79&date=%s"
FEE, REAL = .0695, ("49", "68", "69", "71", "75", "79")
NOTEAM = [c for c in A.TOTAL if not any(w in c for w in ("lineup", "miss", "start"))]


# ---- the frozen model ----
def freeze(g, p, coef):
    """coef = {stat: blend weights} from alternating.book_props."""
    g, p = A.game_inputs(g), A.prop_inputs(p); g, p = g[g.season % 2 == 0], p[p.season % 2 == 0]
    m = A.fit_game(g, NOTEAM, "total"); s, r = m[0], m[-1]
    out = dict(total=dict(cols=NOTEAM, mean=s.mean_.tolist(), scale=s.scale_.tolist(), coef=r.coef_.tolist(), base=float(r.intercept_)), props={})
    for k in A.PROPS:
        q, w = A.fit_prop(p, k); out["props"][k] = dict(cols=A.prop_cols(k), trees=q.booster_.model_to_string(), var=w.tolist(), blend=list(map(float, coef[k])))
    with gzip.open(MODEL, "wt") as f: json.dump(out, f)


def total(M, g): m = M["total"]; return ((g[m["cols"]].astype(float) - m["mean"]) / m["scale"]).to_numpy() @ np.array(m["coef"]) + m["base"]


# ---- upcoming games ----
def upcoming(now, days=3):
    et = pd.Timestamp(now).tz_convert("America/New_York"); out = []
    for d in range(days):
        for e in H.get(H.B + f"scoreboard?limit=100&dates={et + pd.Timedelta(days=d):%Y%m%d}").get("events", []):
            t = {c["homeAway"]: c["team"]["displayName"] for c in e["competitions"][0]["competitors"]}
            out.append(H.game(e) | dict(home_name=t["home"], away_name=t["away"]))
    u = pd.DataFrame(out)
    if not len(u): return u
    u = u[(u.status == "STATUS_SCHEDULED") & u.season_type.isin([2, 3, 5])].drop_duplicates("game_id").copy()
    u[["game_id", "home_id", "away_id"]] = u[["game_id", "home_id", "away_id"]].astype(int); u["tip"] = pd.to_datetime(u.tip, utc=True); u["home_score"] = u["away_score"] = np.nan
    u["date"] = u.tip.dt.tz_convert("America/New_York").dt.tz_localize(None).dt.normalize(); u["hours"] = (u.tip - now).dt.total_seconds() / 3600
    return u[(u.hours > 0) & (u.home_id <= 30) & (u.away_id <= 30)]


def out_players(now):
    """Names ruled Out or Doubtful: the league's latest official report, else ESPN."""
    try:
        import pull
        t = pd.Timestamp(now).tz_convert("America/New_York").tz_localize(None).floor("15min")
        for k in range(12):
            r = pull.report(t - pd.Timedelta(minutes=15 * k))
            if r and r[1]: return {A.plain(" ".join(n.split(", ")[::-1])) for n, s in r[1].items() if s in ("Out", "Doubtful")}, f"official {r[0]:%H:%M}"
    except Exception as e: print("official injury report failed:", repr(e)[:100])
    inj = H.get(H.B + "injuries").get("injuries", [])
    assert inj, "no injury report"
    return {A.plain(x["athlete"]["displayName"]) for t in inj for x in t["injuries"] if x["status"] in ("Out", "Doubtful")}, "espn"


def lineups(ids):
    """{game_id: confirmed starters' ids} for games where ESPN already lists five a side."""
    out = {}
    for i in ids:
        x = [r for r in H.box(i) if r["starter"] and r["athlete_id"]]
        if len(x) == 10 and len({r["team_id"] for r in x}) == 2: out[i] = {int(r["athlete_id"]) for r in x}
    return out


def expected(B, G, u, out, five={}):
    """Stand-in box score rows for games not played yet: everyone who played in the team's last 10 games, is still there and isn't out."""
    b = B[B.minutes > 0].merge(G[["game_id", "date", "season"]], on="game_id").sort_values("date"); rows = []
    now_on = b.drop_duplicates("athlete_id", keep="last").set_index("athlete_id").team_id
    for g in u.itertuples():
        for tid in (g.home_id, g.away_id):
            x = b[(b.team_id == tid) & (b.season == g.season)]; last = x.game_id.drop_duplicates().tail(10); x = x[x.game_id.isin(last)]
            x = x[(x.athlete_id.map(now_on) == tid) & ~x.athlete_display_name.map(A.plain).isin(out)]
            started = set(x.athlete_id[(x.game_id == last.iloc[-1]) & x.starter]) if len(last) else set()
            m = x.groupby("athlete_id").minutes.mean().sort_values(ascending=False)
            started |= set([i for i in m.index if i not in started][:max(5 - len(started), 0)])
            started = five.get(g.game_id, started); x = x.drop_duplicates("athlete_id", keep="last")
            rows.append(x.assign(game_id=g.game_id, starter=x.athlete_id.isin(started), minutes=1.)[B.columns])
    return pd.concat(rows, ignore_index=True)


def inputs(u, out, since=2024, five={}):
    G, B = A.load(since); G = G[G.date < u.date.max() + pd.Timedelta(days=1)]
    G, B = G[~G.game_id.isin(u.game_id)], B[~B.game_id.isin(u.game_id)]
    age = (u.date.min() - G.date.max()).days
    assert age <= 5, f"box scores are {age} days old"
    G["future"], u = False, u.assign(future=True)
    g, p = A.features(pd.concat([G, u[[c for c in G.columns if c in u]]]).sort_values(["tip", "game_id"]), pd.concat([B, expected(B, G, u, out, five)]))
    return g[g.game_id.isin(u.game_id)], p[p.game_id.isin(u.game_id)].merge(u[["game_id", "date"]], on="game_id") if len(p) else p


# ---- the three logs ----
def pick_total(pred, books):
    """books = {book: (line, over odds, under odds)}. (side, line, book, decimal odds, points off the median line)."""
    gap = pred - float(np.median([v[0] for v in books.values()])); side = "over" if gap > 0 else "under"
    b, (line, o, u) = max(books.items(), key=lambda x: (-x[1][0] if side == "over" else x[1][0], float(A.decimal(np.array(x[1][1 if side == "over" else 2])))))
    return side, line, b, float(A.decimal(np.array(o if side == "over" else u))), abs(gap)


def board(u):
    """{game_id: {book: (line, over, under)}} for every game with a posted over/under."""
    out = {}
    for d, x in u.groupby("date"):
        for g in H.get(BOARD % f"{d:%Y%m%d}").get("games", []):
            home = next(t["full_name"] for t in g["teams"] if t["id"] == g["home_team_id"]).split()[-1]; hit = x[x.home_name.str.split().str[-1] == home]
            if len(hit) != 1: continue
            for b, m in (g.get("markets") or {}).items():
                t = {o["side"]: (o["value"], o["odds"]) for o in (m.get("event") or {}).get("total", []) if not o.get("is_live") and o.get("odds")}
                if len(t) == 2 and t["over"][0] == t["under"][0]: out.setdefault(hit.game_id.iloc[0], {})[b] = (t["over"][0], t["over"][1], t["under"][1])
    return {i: v for i, v in out.items() if any(b in REAL for b in v)}


def totals(M, u, g, lines, base):
    pred = dict(zip(g.game_id, total(M, A.game_inputs(g)))); rows = []
    for r in u[u.game_id.isin(lines)].itertuples():
        side, line, b, dec, gap = pick_total(pred[r.game_id], {k: v for k, v in lines[r.game_id].items() if k in REAL})
        tags = "1|2" if gap >= 7.7 else "2" if gap >= 5 else ""
        rows.append(base(r) | dict(log="totals", tags=tags, side=side, line=line, book=b, prob=round(pred[r.game_id], 1), dec=round(dec, 4), opener=lines[r.game_id].get("30", [None])[0],
                                   status="pass" if not tags else "open"))
    return rows


def shooting(u, lines, base, load=A.load):
    """Tags 6 and 7. Never stops the other logs: if it fails, the games are logged as errors."""
    x = u[u.game_id.isin(lines)]; books = {i: {k: v for k, v in lines[i].items() if k in REAL} for i in x.game_id}; rows = []
    try:
        G, B = load(int(x.season.min())); G = G[~G.game_id.isin(x.game_id)]
        g = X.inputs(G, B[B.game_id.isin(G.game_id)], x[["game_id", "season", "date", "home_id", "away_id"]].assign(line=[float(np.median([v[0] for v in books[i].values()])) for i in x.game_id]))
        with gzip.open(X.MODEL, "rt") as f: s = dict(zip(g.game_id, X.score(json.load(f), g))) if len(g) else {}
    except Exception as e: print("shooting failed:", repr(e)[:200]); return [base(r) | dict(log="shooting", tags="", status="error") for r in x.itertuples()]
    for r in x.itertuples():
        if r.game_id not in s: rows.append(base(r) | dict(log="shooting", tags="", status="pass")); continue   # under 10 games played
        z = s[r.game_id]; side, line, b, dec, _ = pick_total(float(np.median([v[0] for v in books[r.game_id].values()])) + np.sign(z), books[r.game_id])
        rows.append(base(r) | dict(log="shooting", tags="6|7" if abs(z) >= X.HIGH else "6" if abs(z) >= X.CUT else "", side=side, line=line, book=b, prob=round(z, 3), dec=round(dec, 4), status="open" if abs(z) >= X.CUT else "pass"))
    return rows


def even_total(ms, cents):
    """The open full-game total priced nearest 50c, or None."""
    q = [(abs((cents(m["bestBidQuote"]) + cents(m["bestAskQuote"])) / 2 - 50), m["slug"], m) for m in ms
         if m["sportsMarketType"].endswith("team_full_game_total") and not m.get("closed") and cents(m.get("bestBidQuote")) and cents(m.get("bestAskQuote"))]
    return min(q)[2] if q and min(q)[0] <= 10 else None


def shooting_us(u, picks, base):
    """Tag 8. picks = {game_id: over or under}."""
    import pull
    rows, left = [], u[u.game_id.isin(picks)]
    for d, x in left.groupby("date"):
        for e, ms in pull.events(d.date()):
            who = {n["name"].split()[-1] for n in e.get("teams", [])}; hit = [r for r in x.itertuples() if {r.home_name.split()[-1], r.away_name.split()[-1]} == who]
            m = even_total(ms, pull.cents) if hit else None
            if not m: continue
            r, over = hit[0], picks[hit[0].game_id] == "over"; b = pull.N.get(f"markets/{m['slug']}/book").get("marketData") or {}
            lv = [(pull.cents(q["px"]), float(q["qty"])) for q in b.get("offers") or []] if over else [(100 - pull.cents(q["px"]), float(q["qty"])) for q in b.get("bids") or []]
            c = pull.fill([q for q in lv if q[0] > 0]); a = c / 100 if c else None
            rows.append(base(r) | dict(log="shooting_us", tags="8", side=picks[r.game_id], line=float(m["line"]), slug=m["slug"], dec=round(1 / (a + FEE * a * (1 - a)), 4) if c else None, status="open" if c else "unfillable"))
    return rows


def chances(M, p):
    import lightgbm as lgb
    for k, m in M["props"].items(): p["q_" + k] = lgb.Booster(model_str=m["trees"]).predict(p[m["cols"]].astype(float))
    p["who"] = p.name.map(A.plain); return p


def at_least(M, r, k, line): return A.prob_at_least(line, r["q_" + k].to_numpy(), r["sd_" + k].to_numpy(), np.array(M["props"][k]["var"]))


def tag_books(S):
    """{(bet): tags} -> rows for tags 3 and 4, merged when both rules make the same bet."""
    S = S.assign(win=np.nan)   # not known yet
    a, b = A.bets(S, "blend", .05, .548).assign(tags="3"), A.bets(S[S.dec * S.fair - 1 < .02], "blend", .03).assign(tags="4")
    key = ["game_id", "who", "stat", "side", "line", "book"]; x = pd.concat([a, b])
    return x.assign(tags=x.groupby(key).tags.transform("|".join)).drop_duplicates(key)


def books(M, p):
    out = []
    for k in A.PROPS:
        b = pd.DataFrame([r for d in p.date.unique() for r in H.props((f"{pd.Timestamp(d):%Y%m%d}", (k, H.KIND[k])))])
        if not len(b): continue
        r, fair = A.book_lines(b); r = r.merge(fair, on=["date", "who", "line"]).merge(p, on=["date", "who"]); r = r[r.line % 1 == .5]
        if not len(r): continue
        r["p"] = at_least(M, r, k, np.floor(r.line) + 1); r["mix"] = A.blend(r.fair, r.p, M["props"][k]["blend"]); out.append(A.sides(r).assign(stat=k))
    return tag_books(pd.concat(out)) if out else pd.DataFrame()


def polymarket(M, p):
    import pull
    kind, rows = {"player_points": "pts", "player_rebounds": "reb", "player_assists": "ast", "player_threes": "fg3"}, []
    for d in p.date.unique():
        for _, ms in pull.events(pd.Timestamp(d).date()):
            for m in ms:
                k = kind.get(m["sportsMarketType"].removeprefix("basketball_")); bid, ask = pull.cents(m.get("bestBidQuote")), pull.cents(m.get("bestAskQuote"))
                if k and not m.get("closed") and bid and ask: rows.append(dict(date=pd.Timestamp(d), who=A.plain(m["title"].rsplit(" ", 2)[0]), stat=k, line=float(m["line"]), slug=m["slug"], yes=ask / 100, no=1 - bid / 100))
    if not rows: return pd.DataFrame()
    r = pd.DataFrame(rows).merge(p, on=["date", "who"]); out = []
    for k, x in r.groupby("stat"): out.append(x.assign(p=at_least(M, x, k, x.line)))
    if not out: return pd.DataFrame()
    S = pick_polymarket(pd.concat(out)); S["status"] = "open"
    for i, z in S.iterrows():   # what $15 really costs, not the displayed price
        b = pull.N.get(f"markets/{z.slug}/book").get("marketData") or {}; time.sleep(1)
        lv = [(pull.cents(x["px"]), float(x["qty"])) for x in b.get("offers") or []] if z.side == "yes" else [(100 - pull.cents(x["px"]), float(x["qty"])) for x in b.get("bids") or []]
        c = pull.fill([x for x in lv if x[0] > 0]); S.at[i, "ask"] = a = c / 100 if c else z.ask
        if not c or z.prob - a - FEE * a * (1 - a) < .05: S.at[i, "status"] = "unfillable"
    S["dec"] = 1 / (S.ask + FEE * S.ask * (1 - S.ask)); return S


def pick_polymarket(r):
    S = pd.concat([r.assign(side="yes", ask=r.yes, prob=r.p), r.assign(side="no", ask=r.no, prob=1 - r.p)], ignore_index=True)
    S["edge"] = S.prob - S.ask - FEE * S.ask * (1 - S.ask); S = S[S.ask.between(.2, .8)].sort_values("edge").drop_duplicates(["game_id", "athlete_id", "stat"], keep="last")
    return S[(S.edge >= .05) & (S.prob >= .6)].copy()


# ---- settling ----
def settle(L, G, B, won):
    """Fill win and pnl (per $1 staked). G = final games, B = their box scores, won = {Polymarket slug: payout of yes}."""
    score, box = G.set_index("game_id"), B.drop_duplicates(["game_id", "athlete_id"]).set_index(["game_id", "athlete_id"]); L = L.copy()
    col = {"pts": "points", "reb": "reb", "ast": "assists", "fg3": "three_point_field_goals_made"}; boxed = set(B.game_id)
    for i, r in L[L.status == "open"].iterrows():
        if r.log == "polymarket":
            if r.slug not in won: continue
            pay = won[r.slug] if r.side == "yes" else 1 - won[r.slug]; L.loc[i, ["win", "pnl", "status"]] = [pay, round(pay * r.dec - 1, 4), "settled" if pay in (0, 1) else "void"]; continue
        if r.game_id not in score.index or r.game_id not in boxed: continue
        if r.log in ("totals", "shooting", "shooting_us"): y = score.home_score[r.game_id] + score.away_score[r.game_id]
        else:
            k = (r.game_id, r.athlete_id); y = box.at[k, col[r.stat]] if k in box.index and box.at[k, "minutes"] > 0 else None   # didn't play: stake back
        d = 0 if y is None else (y - r.line) * (1 if r.side == "over" else -1)
        L.loc[i, ["win", "pnl", "status"]] = [float(d > 0), round(r.dec - 1 if d > 0 else -1., 4), "settled"] if d else [np.nan, 0., "void"]
    return L


def summary(L):
    out = []
    for t, n in NAMES.items():
        x = L[L.tags.fillna("").astype(str).str.split("|").map(lambda z: t in z)]; s, v = x[x.status == "settled"], x[x.status == "void"]
        out.append(dict(test=t, name=n, settled=len(s), open=int((x.status == "open").sum()), void=len(v), unfillable=int((x.status == "unfillable").sum()), won=round(s.win.mean(), 4), breakeven=round((1 / s.dec).mean(), 4),
                        roi=round(pd.concat([s, v]).pnl.mean(), 4), checkpoint="300" if len(s) >= 300 else "100" if len(s) >= 100 else ""))
    return pd.DataFrame(out)


def payouts(L):
    d = L.date[(L.log == "polymarket") & (L.status == "open")].unique(); f = [f"{A.D}/us_prices/{str(x)[:10]}.csv.gz" for x in d]
    m = [pd.read_csv(x, usecols=["slug", "won"]) for x in f if os.path.exists(x)]
    return dict(pd.concat(m).drop_duplicates("slug")[["slug", "won"]].to_numpy()) if m else {}


def main(now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    L = pd.read_csv(LOG, dtype={"tags": str, "slug": str, "book": str}) if os.path.exists(LOG) else pd.DataFrame(columns=FIELDS)
    seen = lambda log: set(L.game_id[L.log == log]); before = len(L), int((L.status == "open").sum()); u = upcoming(now); rows = []
    if len(u):
        base = lambda r: dict(placed_utc=f"{now:%Y-%m-%dT%H:%M:%SZ}", game_id=r.game_id, date=f"{r.date:%Y-%m-%d}", tip=f"{r.tip:%Y-%m-%dT%H:%MZ}", hours=round(r.hours, 2), game=f"{r.away} at {r.home}")
        new = u[~u.game_id.isin(seen("totals")) & (u.hours > 6)]; lines = board(new) if len(new) else {}   # under 6 hours it is no longer an opening line
        soon = u[u.hours.between(8 / 60, 50 / 60) & ~u.game_id.isin(seen("books") & seen("polymarket"))]
        five = lineups(soon.game_id) if len(soon) else {}
        soon = soon[soon.game_id.isin(five) | (soon.hours < 25 / 60)]   # starters not posted yet: wait for the next run while there is time
        if lines or len(soon):
            with gzip.open(MODEL, "rt") as f: M = json.load(f)
            out, src = out_players(now) if len(soon) else (set(), "not needed"); print("injuries:", src, len(out), "out")
            g, p = inputs(u, out, five=five)
            if lines: rows += totals(M, new, g, lines, base) + shooting(new, lines, base)
            if len(soon):
                p = chances(M, A.prop_inputs(p[p.game_id.isin(soon.game_id)])); by = {r.game_id: base(r) | dict(lineup="confirmed" if r.game_id in five else "guessed") for r in soon.itertuples()}
                for log, f in (("books", books), ("polymarket", polymarket)):
                    left = p[~p.game_id.isin(seen(log))]
                    if not len(left): continue
                    try: S = f(M, left)
                    except Exception as e: print(log, "failed, will retry:", repr(e)[:200]); continue
                    for z in S.to_dict("records"):
                        rows.append(by[z["game_id"]] | dict(log=log, tags=z.get("tags", "5"), athlete_id=z["athlete_id"], player=z["name"], stat=z["stat"], side=z["side"], line=z["line"], book=z.get("book"), slug=z.get("slug"),
                                                            prob=round(z["blend"] if log == "books" else z["prob"], 4), fair=round(z["fair"], 4) if "fair" in z else None, dec=round(z["dec"], 4), status=z.get("status", "open")))
                    rows += [by[i] | dict(log=log, tags="", status="pass") for i in left.game_id.unique() if not len(S) or i not in set(S.game_id)]
    want = {r["game_id"]: r["side"] for r in [*L[(L.log == "shooting") & L.tags.isin(["6", "6|7"])].to_dict("records"), *(r for r in rows if r["log"] == "shooting" and r["tags"])] if r["game_id"] not in seen("shooting_us")}
    if len(u) and want:
        try: rows += shooting_us(u, want, base)
        except Exception as e: print("shooting_us failed, will retry:", repr(e)[:200])
    if rows: L = pd.concat([L, pd.DataFrame(rows)], ignore_index=True) if len(L) else pd.DataFrame(rows)
    L = L.reindex(columns=FIELDS)
    if (L.status == "open").any(): L = settle(L, *A.load(now.year - 1), payouts(L))
    if (len(L), int((L.status == "open").sum())) != before or not os.path.exists(SUMMARY): L.to_csv(LOG, index=False); summary(L).to_csv(SUMMARY, index=False)
    print(len(u), "upcoming,", len(rows), "new rows,", (L.status == "open").sum(), "open"); print(summary(L)[["name", "settled", "open", "won", "roi"]].to_string(index=False))


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"]:
        g, p = A.features(*A.load()); g["phase"] = A.phase(g); x = A.prop_inputs(p.merge(g[["game_id", "phase", "date"]], on="game_id"))
        freeze(g, p, {k: A.book_props(x[x.season % 2 == 0], x, k)[["c0", "c1", "c2"]].iloc[0] for k in A.PROPS})
    else: main()
