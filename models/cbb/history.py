"""CBB history back to 2003 -> small tables in data/cbb/, so accuracy ideas can be tested without downloading again.
Source: sportsdataverse's saved copies of ESPN. Runs in the cbb-history workflow (about 2 GB of downloads).
  hist_games           2003+  schedule: teams, conferences, venue, neutral site, scores, tournament note
  hist_team_box        2006+  per team-game box score (possessions = FGA - OREB + TO + 0.44 FTA)
  hist_player_seasons  2006+  per player, team and season: games, starts, minutes and box totals (returning players, transfers)
Season = end year (2027 = 2026-27). Per-game player rows stay out of the repo: ~4 MB a season, box_<season> has 2024+."""
from concurrent.futures import ThreadPoolExecutor
import pandas as pd

LAST = 2027
URL = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_mens_college_basketball_%s/%s_%d.csv"
STATS = ["field_goals_made", "field_goals_attempted", "three_point_field_goals_made", "three_point_field_goals_attempted",
         "free_throws_made", "free_throws_attempted", "offensive_rebounds", "defensive_rebounds", "assists", "steals", "blocks", "turnovers", "fouls"]
SHORT = dict(zip(STATS, ["fgm", "fga", "fg3m", "fg3a", "ftm", "fta", "oreb", "dreb", "ast", "stl", "blk", "tov", "pf"]))


def read(folder, name, season, cols):
    d = pd.read_csv(URL % (folder, name, season), usecols=lambda c: c in cols, low_memory=False)
    return d.reindex(columns=cols).assign(season=season)


def games(y):
    d = read("schedules", "mbb_schedule", y, ["game_id", "season", "date", "season_type", "neutral_site", "conference_competition", "venue_id",
             "venue_address_state", "status_type_name", "home_id", "home_location", "home_conference_id", "home_score",
             "away_id", "away_location", "away_conference_id", "away_score", "notes_headline"])
    return d.drop_duplicates("game_id")


def team_box(y):
    d = read("team_boxscores", "team_box", y, ["game_id", "season", "game_date", "team_id", "opponent_team_id", "team_home_away", "team_score"] + STATS)
    return d.rename(columns=SHORT).drop_duplicates(["game_id", "team_id"])


def players(y):
    d = read("player_boxscores", "player_box", y, ["game_id", "season", "team_id", "athlete_id", "athlete_display_name", "minutes", "starter", "points"] + STATS)
    d = d.drop_duplicates(["game_id", "team_id", "athlete_id"])
    num = ["minutes", "points"] + STATS
    d[num] = d[num].apply(pd.to_numeric, errors="coerce")
    d = d[d.minutes > 0].assign(starter=d.starter.astype(str).str.lower().eq("true"))
    return d.groupby(["season", "team_id", "athlete_id"]).agg(name=("athlete_display_name", "last"), games=("game_id", "size"),
                     starts=("starter", "sum"), **{c: (c, "sum") for c in num}).reset_index().rename(columns=SHORT)


if __name__ == "__main__":
    for name, f, first in (("games", games, 2003), ("team_box", team_box, 2006), ("player_seasons", players, 2006)):
        with ThreadPoolExecutor(2) as ex:
            d = pd.concat(ex.map(f, range(first, LAST + 1)))
        d.to_csv(f"data/cbb/hist_{name}.csv.gz", index=False)
        print(f"{name}: {len(d):,} rows, per season {d.groupby('season').size().to_dict()}")
