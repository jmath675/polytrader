# College basketball line model

Code in `models/cbb/`, data in `data/cbb/` (gzipped). Older raw ESPN odds files (2022-2026, ~14 MB) live only in the project folder `polymarket/models/cbb/data/`.

## v4 (Dec 28, v4.py): the line maker
Spread, total, win chance and moneyline for every D1 game, plus points of value against the book -> `data/cbb/model_lines.csv`, daily with predict.py.
Picks 1.5+ points off the book are logged once, before tip-off, and graded in `data/cbb/model_picks.csv`. How it works: top of `v4.py`.
Design and weights came from even seasons 2010-20 only; odd seasons 2011-21 were scored once, after the design was committed (4ac181d). Reproduce: `python models/cbb/v4.py`.
| Right side when 1.5+ points off | vs opener | vs close |
| --- | --- | --- |
| Spread, odd seasons 2011-21 | 56.5% of 8,330 | 53.8% of 7,580 |
| Spread, 2024-27 (same weights; older models were built on these seasons) | 55.9% of 7,189 | 53.3% of 6,650 |
| Spread, 2008-09 and 2021-22 (added and scored after everything was locked) | 56.7% of 3,569 | 51.7% of 2,692 |
| Total, odd seasons 2011-21 | 56.2% of 9,817 | 52.3% of 11,399 |
| Total, 2008-09 and 2021-22 | 57.0% of 5,064 | 52.9% of 4,168 |
| Total, 2024-27 | 54.7% of 10,104 | **49.9% of 9,313: no edge** |

**Best picks: 60%+ chance of winning at the opener** (`chance`, `total_chance` in model_lines.csv; `chance` in model_picks.csv). Four inputs: how far the line should move toward us, our nudge, how early in the season, how big the line.
| Walk-forward: each season learned from earlier seasons only (`v4.py walk`) | Right | Picks |
| --- | --- | --- |
| Spreads / totals, 2013-27 | 60.4% / 60.9% | 2,141 / 3,027 |
| Both, without the even seasons it was designed on | 60.0% | 3,714 |
| Both, 2024-27 | 59.6% | 1,386 |
- Designed on even seasons 2010-20 (16 versions compared), cutoff committed before scoring (f92ba57). With weights from those six seasons alone the test seasons came to 59.0% of 6,406; more seasons to learn from closed the gap. The score says 62.4%, so it runs 2 points high.
- Same picks a half point worse: about 1 point less. Against the close: 54% (six-season weights). The chance only holds if the line we see is still close to the opener.
- The same score built against the **closing** line (not in the live job): spreads at 55%+ won 54.8% of 4,611 walk-forward (54.7% of 3,601 without design seasons), but 48% of 247 this season,
  and lost 3.5-8.5% at Polymarket US prices (about 220 picks per hour checked). Totals: 48.7% of 261 since 2024, no edge.
  Going for 60% at the close failed: spreads at 57%+ (59.9% of 551 in training, 6 versions tried) won 55.8% of 1,165 walk-forward, 42% of 85 this season.
- KenPom-style ratings (points per possession, pace, from box scores) moved nothing that mattered: 57.2% vs 57.0% at 1.5+ points. Left out.
- 2004-08, scored with locked weights and lines from thepredictiontracker.com: spreads 1.5+ points off beat openers 55.2% of 3,487 (2005-06 on), closes 54.0% of 4,948.
- Break-even at -110 is 52.4%. The spread edge vs the close is about 1 point over that, so it needs good prices.
- **No edge at Polymarket US prices** (2026-27, 2,055 games, ask plus fee): spread picks with positive expected profit were right 50.5% 18h before tip (922, ROI -4.6% +- 3.2) and 51.1% at 12h (1,138, -3.3% +- 2.9);
  totals +0.8% +- 3.8 and -0.3% +- 3.3; first halves and team totals mostly lost. The edge is against sportsbook openers.
- The opener edge fades fast (Dec 2026, 60-90 picks): our side's later line move is worth 0.8 points at open, 0.5 after 2 hours, 0.2 after 14.
- What books miss: big favorites, preseason strength, venue, three-point luck, time zones, back-to-backs. What moves lines most is a team's recent line moves; left out on purpose (money, not basketball).
- Tried on even seasons and dropped: about 30 more inputs, 13 rating settings, boosted trees (no better than the linear model).
- v3 and v2 still write `state/cbb_preds.csv`, because the paper bets read them. `v4_weights.json` is fit on every season, so never backtest with it.

## Player props (Dec 28, props.py)
Points, rebounds, assists, threes: expected minutes x rate, adjusted for our projected score and the opponent. Picks with 3%+ expected profit -> `data/cbb/prop_picks.csv`, logged once and graded.
Learned on 2023-24 (projection) and 2024-25 (opening lines); 2025-26 and this season were scored once, after commit b7880d2. Prices include the vig. Reproduce: `python models/cbb/props.py test`.
| | Picks | Right | ROI (opening line) | ROI (bet365's line) |
| --- | --- | --- | --- | --- |
| 2025-26 | 8,112 | 61.2% | +12.4% +- 1.0 | +12.2% |
| 2026-27 to Dec 27 | 2,541 | 58.3% | +6.9% +- 2.1 | +6.8% |
- **Expect the second row, not the first**: in 2025-26 books set rebounds about 0.25 too high, and blind rebound unders alone made 8%. That lean is gone this season.
- Over 90% of picks are unders. Threes have no edge. Points are the weakest of the other three.
- Never test on the consensus or BetMGM records: whether they exist depends on how the game went, which fakes an edge.
- Checked: box scores equal ESPN's current ones (1,547 players, 0 differences); live code gives the backtest's projections (Dec 20 replay).
- Not known: how much a book will take. College prop limits are small, and Polymarket US and Kalshi showed no college props.

## Data (pulled by .github/workflows/cbb-model.yml on GitHub runners: daily once on main, or push models/cbb/steps.txt to choose steps)
| File | What | Coverage |
| --- | --- | --- |
| espn_games_<season>.csv.gz | Every D1 game: teams, ESPN ids, neutral site, final score | 2019-2027 seasons (~6,000/season) |
| espn_odds_<season>.jsonl.gz | Raw ESPN odds per game (DraftKings / ESPN BET): open + close spread, total, moneyline | 2024-2027 full, 2023 partial, none before |
| lines_<season>.csv.gz | Flattened open/close lines (lines.py) | 2023-2027 |
| preds_<season>.csv.gz | Baseline walk-forward predictions (ratings.py), project folder only | 2019-2027 |
| box_<season>.csv.gz | Player box scores per game (boxscores.py; ESPN summary) | 2024-2027 |
| hist_games, hist_team_box, hist_player_seasons (.csv.gz) | Schedule and scores 2003+; team box scores and player season totals 2006+ (history.py, `cbb-history` job). ESPN marks no neutral courts before 2008: infer them from venue_id | 2003-2027 |
| hist_lines.csv.gz | Opening and closing spread and total, matched to ESPN games (old_seasons.py, from sportsbookreviewsonline.com files) | 2008-2022 |
| hist_props.csv.gz | Player prop lines and odds by book, Action Network (props.py) | Nov 2024 on |
| hist_lineup, hist_first (.csv.gz) | v4's lineup input; each player's first game of the season (old_seasons.py) | 2009-2023 |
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
