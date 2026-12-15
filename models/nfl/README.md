# NFL model v1: team ratings + quarterback value

Files (project folder polymarket/models/nfl/, research branch models/nfl/ + data/nfl/):
- build_tables.py: nflverse play-by-play 2012-2026 -> data/team_games.csv, data/qb_dropbacks.csv
- qb_model.py: walk-forward model, refit every week on past games only (3-season window, 250-day half-life)
  points = mu + home + offense - opp defense + beta x QB value; QB value = starter's EPA/dropback above league average,
  shrunk toward replacement (-0.15, weight 150 dropbacks), 365-day half-life, x 36 dropbacks/game. Shrinkage picked on 2014-2019 only.
- qb_change.py: games where a team's starter changed in-season
- clv_open.py: model vs ESPN opening lines (data/espn_odds.jsonl.gz, pulled by models/nfl/pull_odds.py on GitHub)
- results_v1.txt, results_open.txt: outputs

Known limits: uses the actual starting QB (known at kickoff, not always when the line opens); one opening-line source per game
(5Dimes/Bet365 for older seasons, DraftKings/ESPN BET for recent); closing line is nflverse's.
