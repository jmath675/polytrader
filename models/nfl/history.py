"""NFL history back to 1999 -> small tables in data/nfl/, so accuracy ideas can be tested without downloading again.
Runs in the nfl-history workflow (about 1 GB of downloads).
  games          1999+  schedule, scores, closing spread/total, weather, rest, starters
  team_games     1999+  per game and offense: plays, dropbacks, EPA, success, turnovers, sacks, penalties, seconds of possession, no-huddle
  half_scores    1999+  points by each team in the first half and in regulation
  qb_dropbacks   1999+  per game and QB: dropbacks, EPA (predict.py reads this one)
  qb_depth       2001-2024  weekly depth-chart order of QBs (later seasons are daily files; predict.py reads those live)
  injuries       2009+  final report status (blank statuses dropped)
  snaps          2013+  offense/defense snap share per player and game
  win_totals     2003-2020  preseason win totals
Not rebuilt here: forecast (2021+), hours-ahead Open-Meteo forecasts for outdoor games (historical-forecast-api), over the kickoff hour and
the next three: average wind (mph), precip (mm), snow (cm), temp (F)."""
from concurrent.futures import ProcessPoolExecutor
import pandas as pd
from predict import NV, SCHEDULE

LAST = 2026
OUT = "data/nfl/%s.csv.gz"


def pbp(season):
    cols = ["game_id", "season", "week", "posteam", "play_type", "qb_dropback", "epa", "success", "interception", "fumble_lost", "sack",
            "penalty", "no_huddle", "drive", "drive_time_of_possession", "id", "name", "qtr", "total_home_score", "total_away_score"]
    p = pd.read_csv(f"{NV}/pbp/play_by_play_{season}.csv.gz", usecols=cols, low_memory=False)
    pts = p.groupby(["game_id", "season"])[["total_home_score", "total_away_score"]].max()
    for name, last in (("h1", 2), ("reg", 4)):
        m = p[p.qtr <= last].groupby(["game_id", "season"])[["total_home_score", "total_away_score"]].max()
        pts["home_" + name], pts["away_" + name] = m.total_home_score, m.total_away_score
    pts = pts[["home_h1", "away_h1", "home_reg", "away_reg"]].reset_index()
    top = p.dropna(subset=["posteam", "drive"]).drop_duplicates(["game_id", "posteam", "drive"])
    t = top.drive_time_of_possession.astype(str).str.extract(r"^(\d+):(\d+)$").astype(float)
    top = (t[0] * 60 + t[1]).groupby([top.game_id, top.posteam]).sum(min_count=1).rename("possession_s")
    p = p[p.play_type.isin(["pass", "run"]) & p.epa.notna() & p.posteam.notna()]
    team = p.groupby(["game_id", "season", "week", "posteam"]).agg(plays=("epa", "size"), dropbacks=("qb_dropback", "sum"), epa=("epa", "sum"),
        success=("success", "sum"), interceptions=("interception", "sum"), fumbles_lost=("fumble_lost", "sum"), sacks=("sack", "sum"),
        penalties=("penalty", "sum"), no_huddle=("no_huddle", "sum")).join(top, on=["game_id", "posteam"]).reset_index()
    p = p[p.qb_dropback == 1]
    qb = p.groupby(["game_id", "season", "week", "posteam", "id"]).agg(name=("name", "last"), dropbacks=("epa", "size"), epa=("epa", "sum")).reset_index()
    return team, qb, pts


def save(name, d):
    d.round(3).to_csv(OUT % name, index=False)
    print(f"{name}: {len(d):,} rows, {d.season.min()}-{d.season.max()}")


def many(kind, years, cols):
    return pd.concat([pd.read_csv(f"{NV}/{kind}/{kind}_{y}.csv", usecols=cols, low_memory=False) for y in years])


if __name__ == "__main__":
    save("games", pd.read_csv(SCHEDULE).query("season >= 1999"))
    with ProcessPoolExecutor(3) as ex:
        parts = list(ex.map(pbp, range(1999, LAST + 1)))
    save("team_games", pd.concat([t for t, _, _ in parts]))
    save("qb_dropbacks", pd.concat([q for _, q, _ in parts]))
    save("half_scores", pd.concat([h for _, _, h in parts]))
    dc = many("depth_charts", range(2001, 2025), ["season", "week", "club_code", "position", "depth_team", "gsis_id"])
    save("qb_depth", dc[dc.position == "QB"].drop(columns="position").drop_duplicates())
    inj = many("injuries", range(2009, LAST + 1), ["season", "game_type", "week", "team", "gsis_id", "position", "report_status", "report_primary_injury"])
    save("injuries", inj[inj.report_status.notna()])
    snaps = many("snap_counts", range(2012, LAST + 1), ["season", "week", "team", "pfr_player_id", "position", "offense_pct", "defense_pct"])
    save("snaps", snaps[(snaps.offense_pct > 0) | (snaps.defense_pct > 0)])
    save("win_totals", pd.read_csv(SCHEDULE.replace("games.csv", "win_totals.csv")))
