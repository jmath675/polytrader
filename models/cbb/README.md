# College basketball line model

Code in `models/cbb/`, data in `data/cbb/` (gzipped). Older raw ESPN odds files (2022-2026, ~14 MB) live only in the project folder `polymarket/models/cbb/data/`.

## v4 (Dec 28, v4.py): the line maker
Prices every D1 game (spread, total, win chance, moneyline) into `data/cbb/model_lines.csv`, daily with predict.py. How it works: top of `v4.py`. Weights: `v4_weights.json`.
Designed and fit on 2024-25, scored on 2026-27 (n 7,957; rerun once after fixing a filter that let in small schools). Average points off the closing line: spread v4 1.27, v3 1.56, opener 1.32; total v4 1.89, v3 2.03, opener 2.14.
Off the final margin: v4 9.1, v3 9.16, opener 9.2, close 9.04. It does not beat the close: about 50-52% where it differs by 2+ points, below break-even.
v3 and v2 still write `state/cbb_preds.csv`, because the paper bets read them. Reproduce: `python models/cbb/v4.py`. Saved weights are refit on every season, so never backtest with them.

## Data (pulled by .github/workflows/cbb-model.yml on GitHub runners: daily once on main, or push models/cbb/steps.txt to choose steps)
| File | What | Coverage |
| --- | --- | --- |
| espn_games_<season>.csv.gz | Every D1 game: teams, ESPN ids, neutral site, final score | 2019-2027 seasons (~6,000/season) |
| espn_odds_<season>.jsonl.gz | Raw ESPN odds per game (DraftKings / ESPN BET): open + close spread, total, moneyline | 2024-2027 full, 2023 partial, none before |
| lines_<season>.csv.gz | Flattened open/close lines (lines.py) | 2023-2027 |
| preds_<season>.csv.gz | Baseline walk-forward predictions (ratings.py), project folder only | 2019-2027 |
| box_<season>.csv.gz | Player box scores per game (boxscores.py; ESPN summary) | 2024-2027 |
| hist_games, hist_team_box, hist_player_seasons (.csv.gz) | Schedule and scores 2003+; team box scores and player season totals 2006+ (history.py, `cbb-history` job). ESPN marks no neutral courts before 2008: infer them from venue_id | 2003-2027 |
| preds_v3_2027.csv.gz | v3 walk-forward predictions this season with final scores | 2026-27 |
| inj_<season>.csv.gz | ESPN injury lists: came back empty for every game, so unused | - |
| avail_<season>.csv.gz | Player-availability adjustments per team-game (players.py) | 2024-2027 |
| pm_markets_2027.csv, pm_prices_2027.csv.gz | Polymarket CBB moneyline + most-traded spread rung, matched to ESPN (86%), prices for the last 48h before tip (pm_cbb.py) | 2026-27 |
| preds_v2_all.csv.gz | v2 walk-forward predictions, all seasons (v2.py) | 2019-2027 |
| preds_v2_2027.csv.gz | v2 point-in-time predictions this season, calibrated, with SDs (predict.py) | 2026-27 |

Season = end year (2027 = 2026-27). Torvik (barttorvik.com) answered once, then returned 403 to GitHub runners; not retried. CBBD needs a free key (secret CBBD_API_KEY).

## Baseline model (ratings.py)
Ridge regression on points: offense/defense per team, home court, 40-day half-life decay, prior = 0.6 x last season's ratings. Refit weekly, predicts only games after each refit.

## Baseline results (evaluate.py, 2024-2027 seasons, games after each season's first 30 days, n = 13,175)
See results_baseline.txt. Margin MAE: model 9.07, opening line 8.79, closing line 8.70. The model doesn't beat the close,
but it does lean the same way the line moves: model-vs-open edge correlates 0.17 with the open-to-close move, and games where the model
differs from the opener by 6+ points gained +1.0 point of CLV on average (561 games, 52.6% ATS vs open).

## v2 (Dec 18): what changed and what it shows
- **Tuning** on 2020-23 only: ridge 4, half-life 150 days, carry 0.9 of last season (was 40 days / 0.6). Small grid, flat optimum.
- **Calibration** (2020-23): margin x 0.936, total x 0.819 + 25.58; residual SD margin 11.19, total 16.59.
  P(home covers home line L) = Phi((pred_margin + L) / 11.19). P(over T) = 1 - Phi((T - pred_total) / 16.59).
- **Fixes:** early-season games were dropped (D1 filter needed 10 games); first-week totals were ~40 pts off (no mu prior);
  the last partial week of a season had no predictions; in-game "Live Odds" lines were being read as closing lines (lines.py).
- **predict.py** writes `state/cbb_preds.csv` (upcoming games) and `data/cbb/preds_v2_2027.csv.gz` (point-in-time, this season).

Results (held-out 2024-27, `results_v2.txt`): MAE 8.94 vs open 8.81 vs close 8.75. ATS vs close ~50% at every edge size.
vs the opener: 55.0% (n 746) at edge 4+, 66.3% (n 193) at 6+, but the edge rides on big opener-to-close moves
(sign flips, stale openers, news), so it is not a model that beats the market.

## v3 (Dec 21, v3.py): the model behind the paper bets
Roster turnover + conference average in the preseason rating, and 3-point luck taken out of the training scores. Weights fit on 2009-23.
Held-out 2024-27, all games with a closing line (n 18,877): spread miss 9.03 (with ratings from past closing lines; 9.07 without) vs v2 9.25, open 9.01, close 8.90. Reproduce: `python models/cbb/v3.py`.
A player counts as on the roster once he has appeared this season; before a team's first game it gets average turnover.
v2 still runs as `pred_margin_v2`, so the `cbb_early` paper record stays comparable. What was tried and dropped: `cbb_acc_*` in archive/ideas.csv.

## Player availability (players.py, avail_eval.py; `results_avail.txt`)
CBB version of the NFL QB value: Game Score per minute, shrunk to replacement, times expected minutes, for regulars missing a game
(fresh absences only; 3+ straight games out is already in the rating). Factor fit on 2024, tested 2025-27 (n 9,563):
- Who actually played (look-ahead): MAE 8.991 -> 8.976. Who missed the previous game (known pre-game): 8.991 -> 8.985.
- Neither beats the close (ATS 50-55%, n 160-3,258). Small gain vs the opener (56.8% vs 55.0% at edge 4+). Not used in predict.py.

## vs Polymarket, 2026-27 so far (pm_eval.py; `results_polymarket.txt`; mid prices + US taker fee, optimistic)
- T-6h and T-1h: **Polymarket is better** (Brier: price 0.247 vs model 0.274 on spreads; 0.186 vs 0.202 moneylines).
  Betting the model's disagreements loses 4-25%.
- T-24h spreads (only 451 games had a spread market that early): edge 8%+ hit 56.7% at avg 47.9c (n 252), and the price moved
  +7.1c toward the model by T-1h. Gone by T-12h (50.4%, n 673). Same story as sportsbook openers: the model catches early, thin lines.
- Lead worth paper-tracking: compare the model to each new CBB spread market in its first hours, logging book depth.
