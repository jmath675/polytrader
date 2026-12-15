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

## Upgrades tested Dec 15 (model2.py, starters_pit.py; results_v2.txt, results_v2_polymarket.txt)
- #2 expected QB (previous starter unless Out/Doubtful on the final injury report, then the depth chart; 2025+ uses timestamped charts): picks the actual starter 91.6% of the time. Honest backtest MAE 10.14 vs 10.10 with the actual starter (2020-2026). Keep it: it removes look-ahead.
- #1 team ratings on EPA instead of points (50/75/100% blends, and win-probability-filtered EPA per play): all worse (MAE 10.14 to 10.60). Not kept.
- Found along the way: predictions are ~11% too confident (result vs prediction slope 0.89 on 2014-2019); scaling by 0.89 lowers 2020-2026 MAE from 10.10 to 10.05.
- Against 2026 Polymarket in-week lines, no variant wins above break-even (43 to 51% at |model - line| >= 2, n about 80 to 108).
