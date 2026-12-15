# Backtest suite results

Weekly walk-forward Dec 08, 2025-Dec 06, 2026 (52 re-picks), 1,812-wallet US pool, taken pre-game trades, real Polymarket US
asks 30s after the trader (gate: ask <= trader price), US API taker fee 0.0695·p·(1-p), $10 a bet.
Every idea skips the last 15 min before the game unless it says otherwise. roi = % per bet; lo90/hi90 = 90% range
(weeks resampled); pnl10 = profit at $10 a bet; prior = the result when the idea was first tested.

## Re-run ideas

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_50_10 | LIVE: 50+ copies in 60d, return > 10% | live | 13.2 | 5301 | -0.96 | -4.7 | 2.7 | -509 | 22/52 | +1.5% [-1.8, +4.7], 5/8 green (no 15-min skip) |
| everyone | Copy every trader in the US pool | baseline | 852.3 | 77698 | -0.27 | -2.2 | 1.9 | -2068 | 18/52 | -1.0% |
| bar_30_4 | 30+ copies, return > 4% (auto-keep card) | rejected | 50.5 | 15155 | -0.81 | -3.1 | 1.9 | -1233 | 23/52 | -1.9% |
| bar_50_4 | 50+ copies, return > 4% | rejected | 24.2 | 10267 | -1.37 | -4.3 | 1.8 | -1410 | 25/52 | -0.6% |
| bar_50_0 | 50+ copies, return > 0% | rejected | 32.9 | 14750 | -1.75 | -4.0 | 0.7 | -2585 | 22/52 | -1.4% |
| bar_30_10 | 30+ copies, return > 10% | rejected | 32.1 | 8893 | 0.24 | -2.6 | 3.2 | 212 | 24/52 | 0.0% |
| bar_50_20 | 50+ copies, return > 20% (stricter live bar) | research | 5.0 | 1919 | -1.23 | -8.6 | 6.3 | -237 | 21/52 |  |
| ret_30 | Old scout: return > 30% (10+ copies) | retired | 38.0 | 5052 | 7.04 | -0.0 | 13.3 | 3556 | 27/52 | +16.6% intl; -4.6% in wide US pool |
| clv_2c | CLV scout: avg CLV > 2c on 10+ copies | live (clv_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/52 | +9.0% intl walk-forward; -2.3% on US prices |
| bar_30_4_clv0 | 30+ copies, > 4%, CLV >= 0 | rejected | 0.0 | 0 |  |  |  | 0 | 0/52 | +0.8% |
| millionaires_like | Millionaires scout minus the $250k all-time filter: 30+, > 3%, CLV >= 0 | live (millionaires_usgate pool) | 0.0 | 0 |  |  |  | 0 | 0/52 | not walk-forward tested |
| net_clv_1c | Net CLV (CLV - fee - delay) > 1c and return > 0 (10+ copies) | not built | 0.0 | 0 |  |  |  | 0 | 0/52 | +5.1% [-1.0, +11.9] intl |
| live_look30 | Live bar on a 30-day lookback | research | 5.3 | 4001 | 1.44 | -2.7 | 5.8 | 578 | 25/52 | 30/4 on 30d: -0.3% |
| live_look90 | Live bar on a 90-day lookback | research | 21.4 | 6419 | -1.85 | -5.4 | 1.8 | -1186 | 24/52 | 30/4 on 90d: -1.6% |
| slices_top10 | Trader x sport slices: 30+ copies in that sport, > 10%, top 10 by shrunk return | research | 9.3 | 2861 | 7.28 | 1.9 | 13.2 | 2084 | 35/52 |  |
| slices_top5 | Trader x sport slices, top 5 by shrunk return | research | 4.9 | 1765 | 9.83 | 3.8 | 16.5 | 1734 | 33/52 |  |
| live_no_skip15 | Live traders, without the 15-min pre-game skip | rejected | 13.2 | 5695 | -1.55 | -5.2 | 2.0 | -881 | 23/52 | last 15 min -4.6% vs -1.1% |
| live_skip60 | Live traders, skip the last 60 min before the game | research | 13.2 | 4551 | -0.45 | -4.6 | 3.6 | -205 | 26/52 |  |
| live_50_65c | Live traders, only 50-65c entries | research book | 13.2 | 1952 | -4.09 | -8.3 | -0.0 | -798 | 20/52 | 50-65c -0.5% vs <50c -8%, 65c+ -12% (intl) |
| live_pause50_0 | Live + pause a trader while last 50 copies < 0% | shadow-logged | 13.2 | 4402 | -1.07 | -5.0 | 3.0 | -471 | 24/52 | +6.83% vs +4.95% never-pause (180d, look-ahead pool) |
| live_pause50_m5 | Live + pause while last 50 copies < -5% | shadow-logged | 13.2 | 4853 | -1.51 | -5.4 | 2.2 | -733 | 23/52 | +6.36% |
| live_delay60 | Live, copying 60s after the trader instead of 30s | check | 13.9 | 5391 | -0.94 | -4.9 | 3.3 | -506 | 26/52 | no difference at 1s vs 30-120s |

## How many traders to follow

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_top_all | Live bar, follow everyone who passes | follow-count | 13.2 | 5301 | -0.96 | -4.7 | 2.7 | -509 | 22/52 |  |
| live_top3_ret | Live bar, top 3 by 60d return | follow-count | 2.8 | 1100 | 3.71 | -4.0 | 12.4 | 408 | 26/52 |  |
| live_top5_ret | Live bar, top 5 by 60d return | follow-count | 4.6 | 1824 | 4.17 | -0.9 | 9.8 | 760 | 29/52 |  |
| live_top8_ret | Live bar, top 8 by 60d return | follow-count | 6.8 | 2828 | 3.35 | -1.2 | 7.9 | 948 | 27/52 |  |
| live_top10_ret | Live bar, top 10 by 60d return | follow-count | 7.8 | 3274 | 1.87 | -2.3 | 5.9 | 613 | 25/52 |  |
| live_top12_ret | Live bar, top 12 by 60d return | follow-count | 8.8 | 3617 | 1.11 | -3.0 | 5.1 | 401 | 22/52 |  |
| live_top15_ret | Live bar, top 15 by 60d return | follow-count | 9.8 | 4025 | 0.2 | -3.7 | 4.0 | 82 | 22/52 |  |
| live_top20_ret | Live bar, top 20 by 60d return | follow-count | 11.0 | 4484 | -0.67 | -4.5 | 3.0 | -299 | 22/52 |  |
| live_top3_shrunk | Live bar, top 3 by shrunk 60d return | follow-count | 2.8 | 1442 | 6.26 | 0.3 | 12.9 | 902 | 28/52 |  |
| live_top5_shrunk | Live bar, top 5 by shrunk 60d return | follow-count | 4.6 | 2192 | 5.19 | 0.4 | 9.9 | 1139 | 32/52 |  |
| live_top8_shrunk | Live bar, top 8 by shrunk 60d return | follow-count | 6.8 | 3016 | 3.13 | -1.3 | 7.3 | 945 | 24/52 |  |
| live_top10_shrunk | Live bar, top 10 by shrunk 60d return | follow-count | 7.8 | 3396 | 0.85 | -3.4 | 5.1 | 288 | 23/52 |  |
| live_top12_shrunk | Live bar, top 12 by shrunk 60d return | follow-count | 8.8 | 3748 | 0.76 | -3.4 | 4.7 | 284 | 21/52 |  |
| live_top15_shrunk | Live bar, top 15 by shrunk 60d return | follow-count | 9.8 | 4109 | -0.64 | -4.6 | 3.2 | -262 | 21/52 |  |
| live_top20_shrunk | Live bar, top 20 by shrunk 60d return | follow-count | 11.0 | 4548 | -1.04 | -4.7 | 2.6 | -472 | 21/52 |  |
| live_top3_n | Live bar, top 3 by most copies | follow-count | 2.9 | 1904 | 1.38 | -2.6 | 5.5 | 263 | 23/52 |  |
| live_top5_n | Live bar, top 5 by most copies | follow-count | 4.6 | 2690 | 0.58 | -3.4 | 4.5 | 155 | 23/52 |  |
| live_top8_n | Live bar, top 8 by most copies | follow-count | 6.8 | 3426 | 1.23 | -2.7 | 5.3 | 422 | 21/52 |  |
| live_top10_n | Live bar, top 10 by most copies | follow-count | 7.8 | 3738 | 0.4 | -3.5 | 4.1 | 148 | 22/52 |  |
| live_top12_n | Live bar, top 12 by most copies | follow-count | 8.8 | 4002 | -0.45 | -4.4 | 3.3 | -182 | 23/52 |  |
| live_top15_n | Live bar, top 15 by most copies | follow-count | 9.8 | 4338 | -0.42 | -4.1 | 3.2 | -183 | 24/52 |  |
| live_top20_n | Live bar, top 20 by most copies | follow-count | 11.0 | 4637 | -0.83 | -4.7 | 3.1 | -384 | 22/52 |  |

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
