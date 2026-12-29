"""Paper test of two CBB bets at Polymarket US prices with the API fee, frozen Dec 29 2026: the winner 24h before tip and the total 12h before tip.
The rule is models/polymarket.py's, unchanged: 3c+ expected profit after the fee, sides 5-95c adding up to 100-106c, our chance within 15c of the price,
one bet a game (for totals, the best line). $100 a bet. Weights learned on seasons before 2026-27 (paper_weights.json) stay fixed; ratings keep updating.
Judged once at 100 bets (worse than -10% = drop) and once at 300 (+5% or better = pass). Any change to the rule, weights or hours is a new test.
Our numbers are saved before each bet's hour, and only the last ones saved by then are used, so no later result can leak in.
Usage: python models/cbb/paper.py numbers   -> save our numbers for coming games, and the shares for sale on winners about 24h out
       python models/cbb/paper.py settle    -> data/cbb/paper_bets.csv, from data/cbb/us_prices/ once games finish
       python models/cbb/paper.py freeze    -> how paper_weights.json was made"""
import datetime as dt, glob, json, os, sys, time
sys.path[:0] = ["models", "models/cbb"]
import polymarket as P      # first: it limits numpy to one thread, or the parallel steps crawl
import numpy as np, pandas as pd
START, BETS, STAKE = "2026-12-30", (("winner", "m", "24"), ("total", "t", "12")), 100
D, NUM, WEIGHTS = "data/cbb/", "data/cbb/paper_numbers/", "models/cbb/paper_weights.json"


def rows(d, w):
    """What chance() needs besides the price: where the line should land (first) and our number (ours), for margin and total."""
    import v4
    first, ours = v4.price(d, w, False), v4.price(d, w)
    return pd.DataFrame({"event_id": d.event_id.to_numpy(), "tip": d.date.to_numpy(), "home": d.home.to_numpy(), "away": d.away.to_numpy(), "games": d.games.to_numpy(),
                         "first_m": first[0], "ours_m": ours[0], "first_t": first[1], "ours_t": ours[1]})


def chance(r, line, w, a):
    """v4.chance() from saved numbers: the home side's or the over's chance at this line."""
    import v4
    first, ours = r["first_" + a] - line, r["ours_" + a] - line; ours = ours.where(abs(ours) <= v4.TYPO[a])
    X = np.c_[first, ours - first, ours * np.exp(-r.games / 6), ours * (abs(line) / 10 if a == "m" else (line - 140) / 10)]
    return 1 / (1 + np.exp(-X @ np.array(w["sure_" + a])))


def find(u, r, w, start=START):
    """The bets. u = saved Polymarket US markets, r = saved numbers with the time each was made."""
    import pm_cbb
    kind = {"full_game_winner": "winner", "full_game_total": "total"}; u = u.assign(type=u.type.map(kind)); u = u[u.type.notna() & (u.tip >= start)]
    if u.empty: return u
    g = r.drop_duplicates("event_id", keep="last").assign(date=lambda x: x.tip, home_name=lambda x: x.home, away_name=lambda x: x.away, event_id=lambda x: x.event_id.astype(str))
    ev = u[["event", "tip", "team1", "team2"]].drop_duplicates("event").rename(columns={"team1": "team", "team2": "other"})
    ev = pm_cbb.match(ev, g).dropna(subset=["event_id"]); ev["event_id"] = ev.event_id.astype(int); u = u.merge(ev[["event", "event_id", "team_is_home"]], on="event"); out = []
    for name, a, h in BETS:
        y = P.quotes(u[u.type == name], h)
        if y.empty: continue
        c, e = P.center(y, P.SD[a]); y = y[y.event.isin(e)]; num = pd.Series(c, e.to_numpy())
        q = y[["event_id"]].assign(by=pd.to_datetime(y.tip, utc=True).astype("datetime64[ns, UTC]") - pd.Timedelta(hours=float(h)), i=np.arange(len(y))).sort_values("by")
        q = pd.merge_asof(q, r.assign(made=pd.to_datetime(r.made, utc=True).astype("datetime64[ns, UTC]")).drop(columns=["tip"]).sort_values("made"), left_on="by", right_on="made", by="event_id").sort_values("i").reset_index(drop=True)
        flip = np.where(y.team_is_home.astype(bool), 1, -1) if a == "m" else np.ones(len(y)); c = chance(q, pd.Series(flip * num.reindex(y.event).to_numpy()), w, a)
        out.append(P.bets(y.assign(p=P.cdf(P.inv(y.mid) + flip * P.inv(c)), made=q.made.to_numpy(), hour=h)))
    return pd.concat(out) if out else u.iloc[:0]


def numbers():
    import v4, pull
    now = pd.Timestamp.now(tz="UTC"); day = (now - pd.Timedelta(hours=10)).date()
    up = pd.DataFrame([x for n in range(3) for x in pull.espn_day(day + dt.timedelta(n))]); up = up[up.status == "STATUS_SCHEDULED"].drop_duplicates("event_id") if len(up) else up
    if up.empty: return print("no games scheduled")
    up["neutral"] = up.neutral.astype(str).eq("True"); up[["home_id", "away_id", "event_id"]] = up[["home_id", "away_id", "event_id"]].astype(int)
    (tab, ends, W), ok = v4.setup(v4.LIVE, pre_years=v4.EVEN), v4.d1(v4.LIVE); up = up[up.home_id.isin(ok) & up.away_id.isin(ok)]; tab["player_seasons"] = v4.v3.add_rosters(tab["player_seasons"], v4.LIVE, ok)
    d = v4.features(v4.LIVE, v4.slim(tab, v4.LIVE), ends, W, up); d = d[d.event_id.isin(up.event_id)].reset_index(drop=True)
    names = up.set_index("event_id"); r = rows(d, json.load(open(WEIGHTS))); r = r.assign(made=now.strftime("%Y-%m-%dT%H:%M:%SZ")); r["tip"] = r.event_id.map(names.date)
    os.makedirs(NUM, exist_ok=True); f = f"{NUM}{now.date()}.csv.gz"; old = [pd.read_csv(f)] if os.path.exists(f) else []; pd.concat(old + [r.round(4)]).to_csv(f, index=False); print(len(r), "games' numbers saved")


def shares():
    """Shares for sale at the best price on winners tipping 22-26h from now. Kept for information; it never decides a bet."""
    sys.path.insert(0, "models/nfl"); import us_prices as N
    now = pd.Timestamp.now(tz="UTC"); out = []; off = 0; ev = []
    while True:
        p = N.get("events", limit=100, offset=off, tagSlug="cbb", endDateMin=now.strftime("%Y-%m-%dT%H:%M:%SZ"), endDateMax=(now + pd.Timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")).get("events") or []; ev += p; off += 100
        if len(p) < 100: break
    for m in {m["slug"]: m for e in ev for m in e.get("markets") or [] if m["sportsMarketType"].endswith("full_game_winner") and m.get("gameStartTime")}.values():
        if not pd.Timedelta(hours=22) <= pd.Timestamp(m["gameStartTime"]) - now <= pd.Timedelta(hours=26): continue
        b = N.get(f"markets/{m['slug']}/book").get("marketData") or {}; time.sleep(1); best = lambda k: (float(b[k][0]["px"]["value"]) * 100, float(b[k][0]["qty"])) if b.get(k) else (np.nan, np.nan); (ask, n_l), (bid, n_s) = best("offers"), best("bids")
        out.append((now.strftime("%Y-%m-%dT%H:%M:%SZ"), m["slug"], ask, n_l, 100 - bid, n_s))
    f = D + "paper_shares.csv"; pd.DataFrame(out, columns=["at", "slug", "long_c", "long_shares", "short_c", "short_shares"]).round(2).to_csv(f, mode="a", index=False, header=not os.path.exists(f)); print(len(out), "books saved")


def settle():
    saved = sorted(glob.glob(NUM + "*.csv.gz"))
    if not saved: return print("no numbers saved yet")
    files = [f for f in sorted(glob.glob(D + "us_prices/*.csv.gz")) if os.path.basename(f)[:10] >= "2026-12-29"]
    if not files: return print("no finished games yet")
    b = find(pd.concat([pd.read_csv(f) for f in files]), pd.concat([pd.read_csv(f) for f in saved]), json.load(open(WEIGHTS)))
    if b.empty: return print("no bets yet")
    b["side"] = np.where(b.type == "winner", np.where(b.long, b.team1, b.team2), np.where(b.long, "over", "under")); b["profit"] = STAKE * (b.pay - b.cost) / b.cost
    f = D + "paper_shares.csv"; s = pd.read_csv(f).drop_duplicates("slug", keep="last").set_index("slug") if os.path.exists(f) else pd.DataFrame(columns=["long_shares", "short_shares"]); b["shares"] = np.where(b.type == "winner", np.where(b.long, b.slug.map(s.long_shares), b.slug.map(s.short_shares)), np.nan)
    b = b.sort_values("tip")[["tip", "event", "type", "hour", "side", "line", "p", "cost", "ev", "pay", "profit", "shares", "made"]]; b.round(3).to_csv(D + "paper_bets.csv", index=False)
    for k, q in b.groupby("type"):
        print(k, P.show(q), f"${q.profit.sum():+.0f}", " | ".join(f"at {n}: {P.show(q.head(n))}" for n in (100, 300) if len(q) >= n))


def freeze():
    import v4
    d = v4.add_opens(v4.all_features(*v4.setup(seasons=v4.ALL, pre_years=v4.EVEN), seasons=v4.ALL)); t = d[d.season < v4.LIVE]; w = v4.learn(t); w.update(v4.learn_sure(t)); json.dump(w, open(WEIGHTS, "w"), indent=1); return d, w


if __name__ == "__main__":
    np.seterr(all="ignore")
    if sys.argv[1] == "numbers": numbers(); shares()
    else: {"settle": settle, "freeze": freeze}[sys.argv[1]]()
