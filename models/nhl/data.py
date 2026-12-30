"""One row per NHL game: result, expected goals, starting goalies, and opening and closing moneyline, puck line and total. Season = end year."""
import numpy as np, pandas as pd
NAMES = {"L.A": "LAK", "N.J": "NJD", "S.J": "SJS", "T.B": "TBL", "LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "UTAH": "ARI", "UTA": "ARI"}      # Utah is Arizona's old team


BOOKS = ["DraftKings", "ESPN BET", "Caesars Sportsbook (Colorado)", "Caesars Sportsbook (New Jersey)", "MGM", "Bet365", "SugarHouse", "Unibet"]


def prob(o):
    """Win chance that an American price needs to break even."""
    o = np.asarray(o, float); return np.where(o < 0, -o / (100 - o), 100 / (100 + o))


def pay(o): o = np.asarray(o, float); return np.where(o < 0, 100 / -o, o / 100)


def fair(a, b):
    """The first side's chance with the book's cut taken out."""
    return prob(a) / (prob(a) + prob(b))


def old_odds():
    """sportsbookreviewsonline.com, two rows a game (visitor, home). Its header is one column off, so columns are read by position."""
    d = pd.read_csv("data/nhl/odds_old.csv.gz", low_memory=False); out = []
    for s, q in d.groupby("season"):
        q = q.dropna(axis=1, how="all"); pl = "PuckLine" in q
        cols = ["Date", "Rot", "VH", "Team", "1st", "2nd", "3rd", "Final", "Open", "Close"] + (["PuckLine"] if pl else []) + ["OpenOU", "CloseOU"] + sorted((c for c in q if c.startswith("Unnamed")), key=lambda c: int(c.split()[1]))
        q = q[cols].copy(); q.columns = ["date", "rot", "vh", "team", "p1", "p2", "p3", "final", "ml_open", "ml_close"] + (["pl", "pl_odds"] if pl else []) + ["tot_open", "tot_open_odds", "tot_close", "tot_close_odds"]
        for c in q.columns[7:]: q[c] = pd.to_numeric(q[c].astype(str).str.replace("½", ".5"), errors="coerce")
        q["season"] = s; q["g"] = np.arange(len(q)) // 2; a, h = q.iloc[::2].set_index("g"), q.iloc[1::2].set_index("g")
        ok = (a.vh.isin(["V", "N"]) & h.vh.isin(["H", "N"]) & (a.date == h.date)).to_numpy(); print("dropped", s, (~ok).sum()) if (~ok).any() else None
        x = a.add_suffix("_a").join(h.add_suffix("_h"))[ok]; mmdd = x.date_a.astype(int); year = np.where((mmdd >= 800) if s != 2020 else ((mmdd >= 1000) & (mmdd <= 1231)), s - 1, s)
        x["day"] = pd.to_datetime(year.astype(str) + mmdd.astype(str).str.zfill(4).to_numpy(), format="%Y%m%d", errors="coerce"); out.append(x)
    x = pd.concat(out, ignore_index=True); r = pd.DataFrame({"season": x.season_a, "day": x.day, "home": x.team_h, "away": x.team_a, "hg": x.final_h, "ag": x.final_a})
    for w in ("open", "close"):
        # the visitor's row carries the over price, the home row the under price
        r[f"{w}_ml_h"], r[f"{w}_ml_a"], r[f"{w}_tot"], r[f"{w}_over"], r[f"{w}_under"] = x[f"ml_{w}_h"], x[f"ml_{w}_a"], x[f"tot_{w}_a"], x[f"tot_{w}_odds_a"], x[f"tot_{w}_odds_h"]
    r["pl_h"], r["pl_h_odds"], r["pl_a_odds"] = x.get("pl_h"), x.get("pl_odds_h"), x.get("pl_odds_a")
    return r


def recent_odds(first=2023):
    """ESPN: opening (from late 2023) and closing prices, 2022-23 on, in old_odds()'s columns. One book a game, the first in BOOKS with a two-way price, an opener if any has one."""
    d = pd.read_csv("data/nhl/lines_recent.csv.gz", low_memory=False); d = d[(d.status == "STATUS_FINAL") & d.book.isin(BOOKS)]
    f = lambda c: pd.to_numeric(d[c], errors="coerce"); hold = lambda x, y: (prob(x) + prob(y)); ok = np.ones(len(d), bool)
    for h, v in ((f("close_home_ml").fillna(f("home_ml")), f("close_away_ml").fillna(f("away_ml"))),): ok &= hold(h, v) > 1; ok &= hold(h, v) < 1.08      # regulation-time (3-way) prices fail this
    d = d[ok].assign(rank=lambda x: x.book.map(BOOKS.index) + 100 * x.open_home_ml.isna()).sort_values("rank", kind="stable").drop_duplicates("event_id")
    day = (pd.to_datetime(d.start, utc=True) - pd.Timedelta(hours=10)).dt.tz_localize(None).dt.normalize(); n = lambda c: pd.to_numeric(d[c], errors="coerce")
    r = pd.DataFrame({"season": day.dt.year + (day.dt.month >= 9), "day": day, "home": d.home.replace(NAMES), "away": d.away.replace(NAMES), "hg": n("home_goals"), "ag": n("away_goals")})
    for c, o, z in (("ml_h", "home_ml", "home_ml"), ("ml_a", "away_ml", "away_ml"), ("tot", "total", "total"), ("over", "over", "over"), ("under", "under", "under")):
        r["open_" + c], r["close_" + c] = n("open_" + o), n("close_" + o).fillna(n(z))
    r["pl_h"], r["pl_h_odds"], r["pl_a_odds"] = n("close_home_spread").fillna(n("spread")), n("close_home_spread_odds").fillna(n("home_spread_odds")), n("close_away_spread_odds").fillna(n("away_spread_odds"))
    return r[r.season >= first]


def xg():
    """moneypuck.com, home team's row of every game: goals and expected goals (all situations and 5 on 5)."""
    x = pd.read_csv("data/nhl/xg.csv.gz"); x[["team", "opposingTeam"]] = x[["team", "opposingTeam"]].replace(NAMES); x = x[x.home_or_away == "HOME"]
    a, e = (x[x.situation == k].set_index("gameId") for k in ("all", "5on5"))
    return pd.DataFrame({"season": a.season + 1, "day": pd.to_datetime(a.gameDate.astype(str)), "home": a.team, "away": a.opposingTeam, "playoff": a.playoffGame.astype(bool), "min": a.iceTime / 60, "hg": a.goalsFor, "ag": a.goalsAgainst,
                         "hx": a.scoreVenueAdjustedxGoalsFor, "ax": a.scoreVenueAdjustedxGoalsAgainst, "hx5": e.scoreVenueAdjustedxGoalsFor.reindex(a.index), "ax5": e.scoreVenueAdjustedxGoalsAgainst.reindex(a.index)}).rename_axis("game_id").reset_index()
