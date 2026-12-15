# NFL line-value lab
games.csv: one row per game 2012-2026 (nflverse schedule + closing spread/total, rest, roof, wind, coaches, referee, actual and
expected starting QB ids, QB values, ESPN opening spread 'open' where available, model prediction pred_margin = home margin).
team_games.csv: per game x offense: plays, EPA sum, dropbacks. pm_snapshots.csv: Polymarket implied home spread at T-7d..last (2025-26).
Raw nflverse files (pbp parquet, injuries inj_<year>.csv, depth charts dc_<year>.csv) are in /home/user/nfl/raw/.
Use evaluate.test_rule(name, signal) for every rule. Discovery 2014-2020, holdout 2021-2026.
