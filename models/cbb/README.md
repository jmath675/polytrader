# College basketball line model

All pulled data and outputs are kept in `data/cbb/` (gzipped) on the research branch and copied to the project folder `polymarket/models/cbb/data/`.

## Data (pulled by .github/workflows/cbb-data.yml on GitHub runners; set models/cbb/steps.txt to choose steps)
| File | What | Coverage |
| --- | --- | --- |
| espn_games_<season>.csv.gz | Every D1 game: teams, ESPN ids, neutral site, final score | 2019-2027 seasons (~6,000/season) |
| espn_odds_<season>.jsonl.gz | Raw ESPN odds per game (DraftKings / ESPN BET): open + close spread, total, moneyline | 2024-2027 full, 2023 partial, none before |
| lines_<season>.csv.gz | Flattened open/close lines (lines.py) | 2023-2027 |
| preds_<season>.csv.gz | Walk-forward model predictions (ratings.py) | 2019-2027 |

Season = end year (2027 = 2026-27). Torvik (barttorvik.com) answered once, then returned 403 to GitHub runners; not retried. CBBD needs a free key (secret CBBD_API_KEY).

## Baseline model (ratings.py)
Ridge regression on points: offense/defense per team, home court, 40-day half-life decay, prior = 0.6 x last season's ratings. Refit weekly, predicts only games after each refit.

## Baseline results (evaluate.py, 2024-2027 seasons, games after each season's first 30 days, n = 13,175)
See results_baseline.txt. Margin MAE: model 9.07, opening line 8.79, closing line 8.70. The model doesn't beat the close,
but it does lean the same way the line moves: model-vs-open edge correlates 0.17 with the open-to-close move, and games where the model
differs from the opener by 6+ points gained +1.0 point of CLV on average (561 games, 52.6% ATS vs open).
