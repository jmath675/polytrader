# Backtest suite results

Weekly walk-forward Dec 08, 2025-Dec 06, 2026 (52 re-picks), 1,812-wallet US pool, taken pre-game trades, real Polymarket US
asks 30s after the trader (gate: ask <= trader price), US API taker fee 0.0695·p·(1-p), $10 a bet.
Every idea skips the last 15 min before the game unless it says otherwise. roi = % per bet; lo90/hi90 = 90% range
(weeks resampled); pnl10 = profit at $10 a bet; prior = the result when the idea was first tested.

**Find a test:** search this page for a word (e.g. `conviction`, `slices`); the `source` column says where the
full write-up lives. Add new ideas to `ideas.py`, never a new results file.

![ROI per idea](RESULTS.svg)

## Re-run ideas

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_50_10 | LIVE: 50+ copies in 60d, return > 10% | live | 13.2 | 5276 | -0.67 | -4.5 | 3.0 | -355 | 22/52 | +1.5% [-1.8, +4.7], 5/8 green (no 15-min skip) |
| everyone | Copy every trader in the US pool | baseline | 852.2 | 77448 | -0.16 | -2.1 | 2.1 | -1220 | 19/52 | -1.0% |
| bar_30_4 | 30+ copies, return > 4% (auto-keep card) | rejected | 50.5 | 15126 | -0.65 | -3.0 | 2.1 | -987 | 24/52 | -1.9% |
| bar_50_4 | 50+ copies, return > 4% | rejected | 24.2 | 10254 | -1.24 | -4.1 | 1.9 | -1271 | 25/52 | -0.6% |
| bar_50_0 | 50+ copies, return > 0% | rejected | 32.9 | 14695 | -1.57 | -3.8 | 0.9 | -2310 | 22/52 | -1.4% |
| bar_30_10 | 30+ copies, return > 10% | rejected | 32.1 | 8854 | 0.56 | -2.2 | 3.5 | 494 | 26/52 | 0.0% |
| bar_50_20 | 50+ copies, return > 20% (stricter live bar) | research | 5.0 | 1914 | -1.26 | -8.7 | 6.3 | -241 | 21/52 |  |
| ret_30 | Old scout: return > 30% (10+ copies) | retired | 38.1 | 5032 | 7.21 | 0.0 | 13.5 | 3626 | 28/52 | +16.6% intl; -4.6% in wide US pool |
| clv_2c | CLV scout: avg CLV > 2c on 10+ copies | live (clv_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/52 | +9.0% intl walk-forward; -2.3% on US prices |
| bar_30_4_clv0 | 30+ copies, > 4%, CLV >= 0 | rejected | 0.0 | 0 |  |  |  | 0 | 0/52 | +0.8% |
| millionaires_like | Millionaires scout minus the $250k all-time filter: 30+, > 3%, CLV >= 0 | live (millionaires_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/52 | not walk-forward tested |
| net_clv_1c | Net CLV (CLV - fee - delay) > 1c and return > 0 (10+ copies) | not built | 0.0 | 0 |  |  |  | 0 | 0/52 | +5.1% [-1.0, +11.9] intl |
| live_look30 | Live bar on a 30-day lookback | research | 5.3 | 3981 | 1.72 | -2.5 | 6.0 | 684 | 25/52 | 30/4 on 30d: -0.3% |
| live_look90 | Live bar on a 90-day lookback | research | 21.5 | 6343 | -1.69 | -5.3 | 2.0 | -1071 | 25/52 | 30/4 on 90d: -1.6% |
| slices_top10 | Trader x sport slices: 30+ copies in that sport, > 10%, top 10 by shrunk return | research | 9.3 | 2853 | 7.25 | 1.9 | 13.1 | 2067 | 35/52 |  |
| slices_top5 | Trader x sport slices, top 5 by shrunk return | research | 4.9 | 1757 | 9.78 | 3.7 | 16.4 | 1718 | 33/52 |  |
| live_no_skip15 | Live traders, without the 15-min pre-game skip | rejected | 13.2 | 5670 | -1.28 | -5.0 | 2.2 | -727 | 23/52 | last 15 min -4.6% vs -1.1% |
| live_skip60 | Live traders, skip the last 60 min before the game | research | 13.2 | 4526 | -0.11 | -4.3 | 3.9 | -51 | 26/52 |  |
| live_50_65c | Live traders, only 50-65c entries | research book | 13.2 | 1940 | -3.87 | -8.2 | 0.2 | -751 | 21/52 | 50-65c -0.5% vs <50c -8%, 65c+ -12% (intl) |
| live_pause50_0 | Live + pause a trader while last 50 copies < 0% | shadow-logged | 13.2 | 4378 | -0.6 | -4.6 | 3.4 | -263 | 25/52 | +6.83% vs +4.95% never-pause (180d, look-ahead pool) |
| live_pause50_m5 | Live + pause while last 50 copies < -5% | shadow-logged | 13.2 | 4831 | -1.18 | -5.1 | 2.6 | -568 | 23/52 | +6.36% |
| live_delay60 | Live, copying 60s after the trader instead of 30s | check | 13.9 | 5360 | -0.63 | -4.8 | 3.7 | -339 | 26/52 | no difference at 1s vs 30-120s |

## How many traders to follow

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_top_all | Live bar, follow everyone who passes | follow-count | 13.2 | 5276 | -0.67 | -4.5 | 3.0 | -355 | 22/52 |  |
| live_top3_ret | Live bar, top 3 by 60d return | follow-count | 2.8 | 1097 | 3.5 | -4.2 | 12.3 | 383 | 26/52 |  |
| live_top5_ret | Live bar, top 5 by 60d return | follow-count | 4.6 | 1818 | 3.98 | -1.1 | 9.7 | 724 | 29/52 |  |
| live_top8_ret | Live bar, top 8 by 60d return | follow-count | 6.8 | 2821 | 3.27 | -1.2 | 7.9 | 922 | 27/52 |  |
| live_top10_ret | Live bar, top 10 by 60d return | follow-count | 7.8 | 3261 | 1.98 | -2.1 | 6.0 | 647 | 25/52 |  |
| live_top12_ret | Live bar, top 12 by 60d return | follow-count | 8.8 | 3600 | 1.32 | -2.8 | 5.3 | 475 | 22/52 |  |
| live_top15_ret | Live bar, top 15 by 60d return | follow-count | 9.8 | 4013 | 0.41 | -3.5 | 4.2 | 164 | 23/52 |  |
| live_top20_ret | Live bar, top 20 by 60d return | follow-count | 11.0 | 4465 | -0.46 | -4.2 | 3.2 | -205 | 22/52 |  |
| live_top3_shrunk | Live bar, top 3 by shrunk 60d return | follow-count | 2.8 | 1438 | 6.14 | 0.3 | 12.9 | 883 | 28/52 |  |
| live_top5_shrunk | Live bar, top 5 by shrunk 60d return | follow-count | 4.6 | 2185 | 5.09 | 0.3 | 9.9 | 1113 | 32/52 |  |
| live_top8_shrunk | Live bar, top 8 by shrunk 60d return | follow-count | 6.8 | 3007 | 3.12 | -1.2 | 7.3 | 939 | 24/52 |  |
| live_top10_shrunk | Live bar, top 10 by shrunk 60d return | follow-count | 7.8 | 3382 | 0.98 | -3.3 | 5.2 | 332 | 23/52 |  |
| live_top12_shrunk | Live bar, top 12 by shrunk 60d return | follow-count | 8.8 | 3731 | 0.96 | -3.2 | 4.9 | 358 | 21/52 |  |
| live_top15_shrunk | Live bar, top 15 by shrunk 60d return | follow-count | 9.8 | 4097 | -0.44 | -4.4 | 3.4 | -180 | 21/52 |  |
| live_top20_shrunk | Live bar, top 20 by shrunk 60d return | follow-count | 11.0 | 4527 | -0.79 | -4.5 | 2.9 | -358 | 21/52 |  |
| live_top3_n | Live bar, top 3 by most copies | follow-count | 2.9 | 1889 | 1.47 | -2.4 | 5.6 | 278 | 22/52 |  |
| live_top5_n | Live bar, top 5 by most copies | follow-count | 4.6 | 2675 | 0.92 | -3.2 | 4.8 | 246 | 23/52 |  |
| live_top8_n | Live bar, top 8 by most copies | follow-count | 6.8 | 3409 | 1.56 | -2.3 | 5.5 | 532 | 22/52 |  |
| live_top10_n | Live bar, top 10 by most copies | follow-count | 7.8 | 3721 | 0.69 | -3.2 | 4.5 | 258 | 24/52 |  |
| live_top12_n | Live bar, top 12 by most copies | follow-count | 8.8 | 3985 | -0.18 | -4.1 | 3.7 | -71 | 24/52 |  |
| live_top15_n | Live bar, top 15 by most copies | follow-count | 9.8 | 4320 | -0.15 | -3.8 | 3.6 | -63 | 24/52 |  |
| live_top20_n | Live bar, top 20 by most copies | follow-count | 11.0 | 4616 | -0.51 | -4.4 | 3.4 | -233 | 22/52 |  |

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
