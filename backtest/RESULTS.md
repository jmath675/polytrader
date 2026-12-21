# Backtest suite results

Weekly walk-forward Dec 08, 2025-Dec 13, 2026 (53 re-picks), 1,812-wallet US pool, taken pre-game trades, real Polymarket US
asks 30s after the trader (gate: ask <= trader price), US API taker fee 0.0695·p·(1-p), $10 a bet.
Every idea skips the last 15 min before the game unless it says otherwise. roi = % per bet; lo90/hi90 = 90% range
(weeks resampled); pnl10 = profit at $10 a bet; prior = the result when the idea was first tested.

**Find a test:** search this page for a word (e.g. `conviction`, `slices`); the `source` column says where the
full write-up lives. Add new ideas to `ideas.py`, never a new results file.

![ROI per idea](RESULTS.svg)

## Re-run ideas

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_50_10 | LIVE: 50+ copies in 60d, return > 10% | live | 13.2 | 5468 | -0.25 | -4.1 | 3.4 | -137 | 23/53 | +1.5% [-1.8, +4.7], 5/8 green (no 15-min skip) |
| everyone | Copy every trader in the US pool | baseline | 845.1 | 78239 | -0.17 | -2.0 | 1.9 | -1324 | 20/53 | -1.0% |
| bar_30_4 | 30+ copies, return > 4% (auto-keep card) | rejected | 49.9 | 15342 | -0.68 | -3.0 | 2.0 | -1044 | 25/53 | -1.9% |
| bar_50_4 | 50+ copies, return > 4% | rejected | 23.9 | 10457 | -1.1 | -4.2 | 2.1 | -1146 | 26/53 | -0.6% |
| bar_50_0 | 50+ copies, return > 0% | rejected | 32.8 | 14978 | -1.48 | -4.0 | 1.0 | -2220 | 22/53 | -1.4% |
| bar_30_10 | 30+ copies, return > 10% | rejected | 31.8 | 9072 | 0.74 | -1.9 | 3.7 | 668 | 27/53 | 0.0% |
| bar_50_20 | 50+ copies, return > 20% (stricter live bar) | research | 5.0 | 1987 | -0.61 | -8.7 | 7.0 | -121 | 22/53 |  |
| ret_30 | Old scout: return > 30% (10+ copies) | retired | 37.5 | 5063 | 7.17 | 0.6 | 13.6 | 3632 | 28/53 | +16.6% intl; -4.6% in wide US pool |
| clv_2c | CLV scout: avg CLV > 2c on 10+ copies | live (clv_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/53 | +9.0% intl walk-forward; -2.3% on US prices |
| bar_30_4_clv0 | 30+ copies, > 4%, CLV >= 0 | rejected | 0.0 | 0 |  |  |  | 0 | 0/53 | +0.8% |
| millionaires_like | Millionaires scout minus the $250k all-time filter: 30+, > 3%, CLV >= 0 | live (millionaires_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/53 | not walk-forward tested |
| net_clv_1c | Net CLV (CLV - fee - delay) > 1c and return > 0 (10+ copies) | not built | 0.0 | 0 |  |  |  | 0 | 0/53 | +5.1% [-1.0, +11.9] intl |
| live_look30 | Live bar on a 30-day lookback | research | 5.3 | 4185 | 2.16 | -2.0 | 6.2 | 904 | 26/53 | 30/4 on 30d: -0.3% |
| live_look90 | Live bar on a 90-day lookback | research | 21.4 | 6536 | -1.25 | -4.9 | 2.5 | -816 | 26/53 | 30/4 on 90d: -1.6% |
| slices_top10 | Trader x sport slices: 30+ copies in that sport, > 10%, top 10 by shrunk return | research | 9.3 | 2958 | 7.78 | 2.5 | 13.5 | 2302 | 36/53 |  |
| slices_top5 | Trader x sport slices, top 5 by shrunk return | research | 4.9 | 1818 | 10.5 | 4.3 | 17.4 | 1909 | 34/53 |  |
| live_no_skip15 | Live traders, without the 15-min pre-game skip | rejected | 13.2 | 5885 | -0.81 | -4.5 | 2.6 | -475 | 24/53 | last 15 min -4.6% vs -1.1% |
| live_skip60 | Live traders, skip the last 60 min before the game | research | 13.2 | 4658 | 0.2 | -4.2 | 4.5 | 91 | 27/53 |  |
| live_50_65c | Live traders, only 50-65c entries | research book | 13.2 | 1996 | -3.81 | -7.5 | 0.2 | -760 | 21/53 | 50-65c -0.5% vs <50c -8%, 65c+ -12% (intl) |
| live_pause50_0 | Live + pause a trader while last 50 copies < 0% | shadow-logged | 13.2 | 4566 | -0.01 | -4.4 | 4.0 | -5 | 26/53 | +6.83% vs +4.95% never-pause (180d, look-ahead pool) |
| live_pause50_m5 | Live + pause while last 50 copies < -5% | shadow-logged | 13.2 | 5019 | -0.62 | -4.6 | 3.2 | -310 | 24/53 | +6.36% |
| live_delay60 | Live, copying 60s after the trader instead of 30s | check | 13.8 | 5548 | -0.27 | -4.7 | 4.1 | -150 | 27/53 | no difference at 1s vs 30-120s |

## How many traders to follow

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_top_all | Live bar, follow everyone who passes | follow-count | 13.2 | 5468 | -0.25 | -4.1 | 3.4 | -137 | 23/53 |  |
| live_top3_ret | Live bar, top 3 by 60d return | follow-count | 2.8 | 1108 | 3.7 | -3.8 | 12.1 | 410 | 27/53 |  |
| live_top5_ret | Live bar, top 5 by 60d return | follow-count | 4.6 | 1913 | 4.57 | -0.7 | 10.2 | 874 | 30/53 |  |
| live_top8_ret | Live bar, top 8 by 60d return | follow-count | 6.8 | 2975 | 3.59 | -0.4 | 8.0 | 1069 | 28/53 |  |
| live_top10_ret | Live bar, top 10 by 60d return | follow-count | 7.9 | 3450 | 2.54 | -1.4 | 6.6 | 875 | 26/53 |  |
| live_top12_ret | Live bar, top 12 by 60d return | follow-count | 8.8 | 3792 | 1.83 | -1.9 | 5.9 | 693 | 23/53 |  |
| live_top15_ret | Live bar, top 15 by 60d return | follow-count | 9.8 | 4205 | 0.91 | -2.7 | 4.6 | 382 | 24/53 |  |
| live_top20_ret | Live bar, top 20 by 60d return | follow-count | 11.0 | 4657 | 0.03 | -3.6 | 3.7 | 13 | 23/53 |  |
| live_top3_shrunk | Live bar, top 3 by shrunk 60d return | follow-count | 2.8 | 1465 | 6.44 | -0.2 | 12.9 | 943 | 30/53 |  |
| live_top5_shrunk | Live bar, top 5 by shrunk 60d return | follow-count | 4.6 | 2331 | 5.51 | 1.0 | 10.4 | 1285 | 33/53 |  |
| live_top8_shrunk | Live bar, top 8 by shrunk 60d return | follow-count | 6.8 | 3185 | 3.9 | -0.4 | 8.0 | 1243 | 25/53 |  |
| live_top10_shrunk | Live bar, top 10 by shrunk 60d return | follow-count | 7.9 | 3567 | 1.65 | -2.6 | 5.9 | 587 | 24/53 |  |
| live_top12_shrunk | Live bar, top 12 by shrunk 60d return | follow-count | 8.8 | 3923 | 1.47 | -2.6 | 5.5 | 576 | 22/53 |  |
| live_top15_shrunk | Live bar, top 15 by shrunk 60d return | follow-count | 9.8 | 4289 | 0.09 | -3.7 | 3.9 | 38 | 22/53 |  |
| live_top20_shrunk | Live bar, top 20 by shrunk 60d return | follow-count | 11.0 | 4719 | -0.3 | -4.0 | 3.4 | -140 | 22/53 |  |
| live_top3_n | Live bar, top 3 by most copies | follow-count | 2.9 | 1967 | 1.81 | -2.2 | 5.7 | 356 | 23/53 |  |
| live_top5_n | Live bar, top 5 by most copies | follow-count | 4.6 | 2817 | 1.41 | -2.4 | 5.3 | 397 | 24/53 |  |
| live_top8_n | Live bar, top 8 by most copies | follow-count | 6.8 | 3592 | 2.11 | -1.7 | 6.1 | 757 | 23/53 |  |
| live_top10_n | Live bar, top 10 by most copies | follow-count | 7.9 | 3910 | 1.22 | -2.4 | 5.1 | 478 | 25/53 |  |
| live_top12_n | Live bar, top 12 by most copies | follow-count | 8.8 | 4177 | 0.35 | -3.5 | 4.3 | 147 | 25/53 |  |
| live_top15_n | Live bar, top 15 by most copies | follow-count | 9.8 | 4512 | 0.34 | -3.3 | 4.1 | 155 | 25/53 |  |
| live_top20_n | Live bar, top 20 by most copies | follow-count | 11.0 | 4808 | -0.03 | -4.0 | 3.7 | -15 | 23/53 |  |

## Record-only ideas (not replayable on this data)

| id | what | status | date | source | prior |
|---|---|---|---|---|---|
| taker_only | Copy only trades the trader took (not resting-order fills) | live | 2026-12-10 | RESEARCH_LOG Dec 10 | taken +4.2% vs all fills -2.5% (75d, real US prices); built into this dataset |
| conflict_rule | Never hold both sides; follow the better trader in that sport/market | live | 2026-12-10 | STRATEGY_SUMMARY 4 | fired once live; no measurable effect yet |
| us_gate_tolerance | Buy when US ask <= trader price + 1c/2c | rejected | 2026-12-04 | audits/rule_audit | extra bets lost -12% to -15% |
| limit_orders | Limit order at the trader's price (maker, no fee) | research books | 2026-12-03 | RESEARCH_LOG item 14 | rarely fill (2 of 21 for HRH); fills judged on intl tape |
| conviction_sizing | Stake 0.5-2x by trader's bet size vs usual | research book (PR 16) | 2026-12-14 | STRATEGY_SUMMARY 8 | +6.9% vs flat +4.4% |
| kelly_sizing | Kelly stake from trailing record | rejected | 2026-12-14 | research/best_practices | -1 to -2%, drawdown 60%+ |
| drawdown_stop | Stop after a drawdown | rejected | 2026-12-14 | research/best_practices | costs profit |
| per_game_cap | Cap bets per game | rejected | 2026-12-14 | research/best_practices | later bets in a game are no worse |
| due_hot_hand | Bet 1.5-2x after losing (or winning) weeks | rejected | 2026-12-04 | PAUSE_RULES.md | no due or hot-hand effect |
| clv_bench | Bench trader while last 15 CLV < 0 | rejected | 2026-12-04 | PAUSE_RULES.md | +3.54% vs +4.95% |
| losing_market_cut | Cut trader x market after 50+ bets at < -10% | not built | 2026-12-10 | RESEARCH_LOG Dec 10 | +0.2 pts per bet |
| slice_filter | Skip trader x sport slices with CLV <= 0 | live (scout books) | 2026-12-04 | RESEARCH_LOG item 18 | +2.2% vs -0.6% intl; on US prices no better than whole traders |
| consensus_sizing | Size up when several traders agree | rejected | 2026-12-03 | RESEARCH_LOG item 14 | no gain |
| hrh_hot_week | Pause HomeRunHazard after his best weeks | research (hrh_usgate) | 2026-11-30 | RESEARCH_LOG item 7 | next fills -5.3% after top-20% weeks |
| fast_copy | Websocket copy in ~1s instead of 30s | live | 2026-12-04 | RESEARCH_LOG item 18 | +0.5 to +1.2 pts intl; no difference on US prices |
| first_mover | Copy only first movers (no price rise in the 5 min before) | rejected | 2026-12-14 | research/roi_ideas | +2.2% (1,073) vs chasers +7.2% (876) |
| price_cushion | Buy only when ask <= trader price minus 0.5-2c | rejected | 2026-12-14 | research/roi_ideas | ROI +11 to +14% but profit -$110 to -$522 |
| sell_at_kickoff | Sell the copy at kickoff instead of holding | rejected | 2026-12-14 | research/roi_ideas | -5.5%, -$1,935 [-2,965, -979] |
| trader_profiles | Filter by trader profile (sectors, streak, form) | rejected (vetted pools) | 2026-12-14 | tools/profiles.py | no gain on vetted pools; helps only a weak wide pool |
| own_size | Copy top 5 at their own bet size | rejected | 2026-12-15 | research/own_size | +8.1% [-4.3, +19.5] uncapped, max DD $6,073; not bankroll-safe |
| conviction_cap | Conviction sizing with a cap above 2x (3x-5x, none) | rejected | 2026-12-15 | research/cap_test | ROI flat ~+2.7%, drawdown up (no cap DD $1,672) |
| steam_follow | Follow sharp 3c+ line moves on intl Polymarket | rejected | 2026-12-15 | research/steam | -6.6% a bet (157), CLV -0.9c |
| nfl_trends | 31 podcast-style NFL betting trends | research | 2026-12-15 | backtest/nfl_trends.py | 0 of 31 significant out of sample; wind 15+ mph unders 57.5% (179) |
| nfl_model_trust | Copy only when the NFL model agrees with the trader | rejected | 2026-12-15 | backtest/TRUST_NFL.md | agree +1.4% vs disagree +5.4% (4,919 picks) |
| time_cap_48h | Skip bets placed 48h+ before the game | rejected | 2026-12-15 | timing/REPORT.md | loss was postponed games; without them 2d+ +2.4% vs +0.4% |
| slices_mtype | Trader x market-type slices (ml/spread/total) | rejected | 2026-12-16 | backtest/slices.py | top 10 +1.6%, second half -5.6%; sport slices do better |
| top5_strong_sports | Top 5 traders, only their strong sports | rejected | 2026-12-16 | backtest/slices.py | +7.7% all, second half -2.1% |
| agreement_bets | Bet more when another tracked trader is on the same side | research | 2026-12-16 | backtest/slices.py | +20.8% agreed vs +3.1% solo (250); -2.0% without the 10 best bets |
