"""NFL player props. For now: `data` saves every QB/RB/WR/TE game since 1999 -> data/nfl/player_games.csv.gz (runs in the nfl-independent workflow)."""
import os, sys
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import predict as N

PLAYERS = "data/nfl/player_games.csv.gz"
COLS = ["season", "week", "game_id", "team", "opponent_team", "player_id", "player_display_name", "position", "attempts", "completions", "passing_yards",
        "passing_tds", "carries", "rushing_yards", "rushing_tds", "targets", "receptions", "receiving_yards", "receiving_tds"]


def games(season):
    d = pd.read_csv(f"{N.NV}/stats_player/stats_player_week_{season}.csv", usecols=COLS, low_memory=False)
    return d[(d.attempts + d.carries + d.targets) > 0].replace({"team": N.MOVED, "opponent_team": N.MOVED})


def data():
    with ThreadPoolExecutor(4) as ex:
        d = pd.concat(ex.map(games, range(1999, 2027)))
    d[(d.season < 2026) | (d.week <= 15)][COLS].to_csv(PLAYERS, index=False)


if __name__ == "__main__":
    data()
