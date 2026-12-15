"""Aggregate nflverse play-by-play into small tables:
- data/team_games.csv: per game x offense: plays, EPA, dropbacks, starter-QB dropbacks
- data/qb_dropbacks.csv: per game x QB: dropbacks, EPA sum
Plays = run/pass with EPA (no special teams, no kneels)."""
import glob, pandas as pd
cols = ["game_id", "season", "week", "season_type", "posteam", "defteam", "play_type", "qb_dropback", "epa", "id", "name"]
tg, qb = [], []
for f in sorted(glob.glob("raw/pbp_*.parquet")):
    p = pd.read_parquet(f, columns=cols)
    p = p[p.play_type.isin(["pass", "run"]) & p.epa.notna() & p.posteam.notna()]
    tg.append(p.groupby(["game_id", "season", "week", "posteam", "defteam"]).agg(plays=("epa", "size"), epa=("epa", "sum"), dropbacks=("qb_dropback", "sum")).reset_index())
    d = p[p.qb_dropback == 1]
    qb.append(d.groupby(["game_id", "season", "week", "posteam", "id"]).agg(name=("name", "last"), dropbacks=("epa", "size"), epa=("epa", "sum")).reset_index())
    print(f, len(p))
pd.concat(tg).to_csv("data/team_games.csv", index=False)
pd.concat(qb).to_csv("data/qb_dropbacks.csv", index=False)
