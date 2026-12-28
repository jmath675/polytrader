"""Data for testing CBB ideas on seasons before 2024. Runs in the cbb-old-seasons workflow; commits small files only.
  lineups  -> data/cbb/hist_lineup.csv.gz: v4.lineup() for every game 2007-23, from per-game player boxes (about 1.5 GB, not kept)
  first    -> data/cbb/hist_first.csv.gz: which of his team's games each player first appeared in (1 = opener), 2007-23, so tests don't know about a season-long injury early
  props    -> data/cbb/hist_props.csv.gz: player prop lines from Nov 2024 (props.py)
  odds DIR -> data/cbb/hist_lines.csv.gz: opening and closing spread and total, 2008-21, from sportsbookreviewsonline.com's yearly files
              (copies: github.com/ajhildebrand/WinLossSequencesSpring24, sportsbookreviewsonline/ncaab/raw_data/sbro_ncaab_<start year>.xlsx, saved as sbro_<year>.xlsx)
  web      -> adds 2021-22 to hist_lines, read from the site's own page (2022-23 has no table there). Run after odds
Usage: python models/cbb/old_seasons.py lineups | first | props | web | tracker | odds DIR"""
import sys
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
sys.path.insert(0, "models/cbb")
import history as H, v4


def lineup_season(s):
    d = H.read("player_boxscores", "player_box", s, ["game_id", "team_id", "athlete_id", "minutes", "points"] + H.STATS).drop_duplicates(["game_id", "team_id", "athlete_id"])
    num = ["minutes", "points"] + H.STATS; d[num] = d[num].apply(pd.to_numeric, errors="coerce")
    d = d[d.minutes > 0].fillna(0).rename(columns=H.SHORT)
    b = d.assign(gs=v4.game_score(d)).rename(columns={"game_id": "event_id", "minutes": "min"})[["event_id", "team_id", "athlete_id", "min", "gs"]]
    p = pd.read_csv("data/cbb/hist_player_seasons.csv.gz"); g = pd.read_csv("data/cbb/hist_games.csv.gz", low_memory=False)
    g = g[(g.season == s) & (g.status_type_name == "STATUS_FINAL")].rename(columns={"game_id": "event_id"})
    g["day"] = (pd.to_datetime(g.date, utc=True) - pd.Timedelta(hours=10)).dt.floor("D").dt.tz_localize(None)
    g = g.sort_values("day", kind="stable").reset_index(drop=True)
    L = v4.lineup(g, b, p[p.season == s - 1])
    return pd.DataFrame({"event_id": g.event_id, "season": s, "home": L["home"].round(3), "away": L["away"].round(3)})


def first_season(s):
    d = H.read("player_boxscores", "player_box", s, ["game_id", "team_id", "athlete_id", "minutes"])
    d = d[pd.to_numeric(d.minutes, errors="coerce") > 0].rename(columns={"game_id": "event_id"})
    g = pd.read_csv("data/cbb/hist_games.csv.gz", low_memory=False)
    return v4.first_games(d, g.drop_duplicates("game_id").set_index("game_id").date).assign(season=s)


def sbr(path, start):
    """One yearly file -> one row per game. Two rows a game: one has the total, the favorite's row has the spread. That can swap between open and close."""
    d = path if isinstance(path, pd.DataFrame) else pd.read_excel(path).reset_index(drop=True)
    d.columns = [str(c).strip() for c in d.columns]
    val = lambda c: pd.to_numeric(d[c].astype(str).str.strip().str.lower().replace({"pk": "0", "p": "0"}), errors="coerce")
    d["o"], d["c"], d["pts"] = val("Open"), val("Close"), val("Final")
    a, b = d.iloc[0::2].reset_index(drop=True), d.iloc[1::2].reset_index(drop=True)
    a = a.iloc[:len(b)]
    out = pd.DataFrame({"a": a.Team, "b": b.Team, "a_pts": a.pts, "b_pts": b.pts, "md": pd.to_numeric(a.Date, errors="coerce").fillna(0), "ok": pd.to_numeric(a.Rot, errors="coerce") + 1 == pd.to_numeric(b.Rot, errors="coerce")})
    out["day"] = pd.to_datetime((start + (out.md < 800)).astype(str) + out.md.astype(int).astype(str).str.zfill(4), format="%Y%m%d", errors="coerce")
    for k, n in (("o", "open"), ("c", "close")):
        x, y = a[k], b[k]
        tot, spr = (lambda v: v.between(90, 220)), (lambda v: v.between(0, 60))
        out[n + "_total"] = x.where(tot(x), y.where(tot(y)))
        out[n + "_b"] = y.where(spr(y) & ~spr(x), (-x).where(spr(x) & ~spr(y)))      # points the second team is favored by; blank if unclear
    return out[out.ok & out.day.notna()].dropna(subset=["a_pts", "b_pts"])


def match(o, g):
    """Games paired by day and final score, then odds-site names learned from those pairs settle the rest (scores that were typed wrong, ties between games)."""
    side = lambda x, y: pd.DataFrame({"event_id": g.event_id, "day": g.day, "home_id": g.home_id, "away_id": g.away_id, "a_pts": g[x + "_score"], "b_pts": g[y + "_score"],
                                      "ta": g[x + "_id"], "tb": g[y + "_id"], "flip": x == "home"})
    G = pd.concat([side("away", "home"), side("home", "away")]); o = o.assign(i=range(len(o)))
    m = o.merge(G, on=["day", "a_pts", "b_pts"]); one = m[~m.duplicated("i", keep=False)]
    names = pd.concat([one[["a", "ta"]].set_axis(["n", "t"], axis=1), one[["b", "tb"]].set_axis(["n", "t"], axis=1)])
    c = names.value_counts().reset_index(name="k"); c["share"] = c.k / c.groupby("n").k.transform("sum")
    ids = c[(c.k >= 3) & (c.share > .8)].set_index("n").t
    r = o.assign(ta=o.a.map(ids), tb=o.b.map(ids)).dropna(subset=["ta", "tb"]).merge(G.drop(columns=["a_pts", "b_pts"]), on=["ta", "tb"], suffixes=("", "_g"))
    r = r[(r.day - r.day_g).abs() <= pd.Timedelta(days=1)]
    r = r[~r.duplicated("i", keep=False) & ~r.duplicated("event_id", keep=False)]
    both = one.merge(r[["i", "event_id"]], on="i"); print("   the two ways of matching disagree on", (both.event_id_x != both.event_id_y).sum(), "of", len(both))
    r = pd.concat([r, one[~one.i.isin(r.i) & ~one.event_id.isin(r.event_id)]]).drop_duplicates("event_id", keep=False)
    sign = r.flip.map({True: 1, False: -1})      # home spread: negative = home favored; b is the home team unless flipped
    return pd.DataFrame({"event_id": r.event_id, "open_spread": sign * r.open_b, "close_spread": sign * r.close_b, "open_total": r.open_total, "close_total": r.close_total})


def odds(folder):
    rows = []
    for s in range(2008, 2022):
        g = v4.load(s); g = g.assign(day=g.day.dt.tz_localize(None)); o = sbr(f"{folder}/sbro_{s - 1}.xlsx", s - 1)
        x = match(o, g).assign(season=s); rows.append(x)
        t = x.merge(g, on="event_id"); m = t.home_score - t.away_score; ok = t.close_spread.notna() & t.open_spread.notna()
        miss = lambda c: (m + t[c])[ok].abs().mean()
        print(s, f"odds rows {len(o)}, games {len(g)}, matched {len(x)}, open+close {ok.sum()} | miss: open {miss('open_spread'):.2f}, close {miss('close_spread'):.2f}, flipped sign {(m - t.close_spread)[ok].abs().mean():.2f}"
              f" | total close {(t.home_score + t.away_score - t.close_total).abs().mean():.2f} | moved {(t.open_spread - t.close_spread).abs().mean():.2f}, 8+ {((t.open_spread - t.close_spread).abs() >= 8).mean():.3f}")
    pd.concat(rows).to_csv("data/cbb/hist_lines.csv.gz", index=False)


def web():
    import io, requests
    rows = []
    for s in (2022, 2023):
        r = requests.get(f"https://www.sportsbookreviewsonline.com/scoresoddsarchives/ncaa-basketball-{s - 1}-{s % 100}/", headers={"User-Agent": "Mozilla/5.0"}, timeout=90)
        print(s, r.status_code, len(r.content))
        if not r.ok: continue
        try: t = max(pd.read_html(io.StringIO(r.text), flavor="lxml"), key=len)
        except ValueError as x: print(s, "no table on the page:", x); continue
        if "Team" not in [str(c).strip() for c in t.columns]: t = t.iloc[1:].set_axis([str(c).strip() for c in t.iloc[0]], axis=1).reset_index(drop=True)
        print(list(t.columns), len(t)); g = v4.load(s); x = match(sbr(t, s - 1), g.assign(day=g.day.dt.tz_localize(None))); print(s, "games", len(g), "matched", len(x), "open", x.open_spread.notna().sum(), "close", x.close_spread.notna().sum())
        rows.append(x.assign(season=s))
    if rows:
        new, old = pd.concat(rows), pd.read_csv("data/cbb/hist_lines.csv.gz")
        pd.concat([old[~old.season.isin(new.season)], new]).to_csv("data/cbb/hist_lines.csv.gz", index=False)


def tracker():
    """Looks for thepredictiontracker.com's yearly college basketball files (opening and closing line, final score) before 2008."""
    import requests
    for y in range(0, 9):
        for u in (f"https://www.thepredictiontracker.com/ncaabb{y:02d}.csv", f"https://www.thepredictiontracker.com/ncaabb{2000 + y}.csv", f"https://www.thepredictiontracker.com/bb{y:02d}.csv"):
            try: r = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=40)
            except requests.RequestException as x: print("TRACKER", u, type(x).__name__); continue
            good = r.ok and "," in r.text[:200] and "<html" not in r.text[:500].lower()
            print("TRACKER", u, r.status_code, len(r.content), " / ".join(r.text.splitlines()[:2])[:300] if good else "")
            if good: open(f"data/cbb/hist_tracker_{2000 + y}.csv", "wb").write(r.content); break


if __name__ == "__main__":
    if "first" in sys.argv:
        with ProcessPoolExecutor(3) as ex: d = pd.concat(ex.map(first_season, range(2007, 2024)))
        d.to_csv("data/cbb/hist_first.csv.gz", index=False); print(len(d), "first 5 games:", (d["first"] <= 5).groupby(d.season).mean().round(3).to_dict())
    if "props" in sys.argv:
        import props; props.pull()
    if "tracker" in sys.argv: tracker()
    if "web" in sys.argv: web()
    if "odds" in sys.argv: odds(sys.argv[sys.argv.index("odds") + 1])
    if "lineups" in sys.argv:
        with ProcessPoolExecutor(3) as ex: d = pd.concat(ex.map(lineup_season, range(2007, 2024)))
        d.to_csv("data/cbb/hist_lineup.csv.gz", index=False); print(len(d), d.groupby("season").home.std().round(2).to_dict())
