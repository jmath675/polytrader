"""Data for testing CBB ideas on seasons before 2024. Runs in the cbb-old-seasons workflow; commits small files only.
  lineups  -> data/cbb/hist_lineup.csv.gz: v4.lineup() for every game 2009-23, from per-game player boxes (about 1.5 GB, not kept)
Usage: python models/cbb/old_seasons.py lineups"""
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


if __name__ == "__main__":
    if "lineups" in sys.argv:
        with ProcessPoolExecutor(3) as ex: d = pd.concat(ex.map(lineup_season, range(2009, 2024)))
        d.to_csv("data/cbb/hist_lineup.csv.gz", index=False); print(len(d), d.groupby("season").home.std().round(2).to_dict())
