# Backtest suite results

Weekly walk-forward Oct 5-Nov 29, 2026 (8 re-picks), 1,068-wallet US pool, taken pre-game trades, real Polymarket US
asks 30s after the trader (gate: ask <= trader price), US API taker fee 0.0695·p·(1-p), $10 a bet.
Every idea skips the last 15 min before the game unless it says otherwise. roi = % per bet; lo90/hi90 = 90% range
(weeks resampled); pnl10 = profit at $10 a bet; prior = the result when the idea was first tested.

## Re-run ideas

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_50_10 | LIVE: 50+ copies in 60d, return > 10% | live | 21.2 | 1806 | 1.72 | -2.0 | 5.3 | 311 | 4/8 | +1.5% [-1.8, +4.7], 5/8 green (no 15-min skip) |
| everyone | Copy every trader in the US pool | baseline | 900.2 | 22721 | -0.9 | -2.7 | 0.9 | -2034 | 4/8 | -1.0% |
| bar_30_4 | 30+ copies, return > 4% (auto-keep card) | rejected | 87.4 | 5301 | -1.89 | -4.0 | 0.4 | -1002 | 2/8 | -1.9% |
| bar_50_4 | 50+ copies, return > 4% | rejected | 41.4 | 3514 | -0.83 | -3.6 | 2.0 | -291 | 3/8 | -0.6% |
| bar_50_0 | 50+ copies, return > 0% | rejected | 58.9 | 5179 | -1.98 | -4.3 | 0.2 | -1026 | 3/8 | -1.4% |
| bar_30_10 | 30+ copies, return > 10% | rejected | 50.5 | 2896 | 0.08 | -3.9 | 4.8 | 22 | 4/8 | 0.0% |
| bar_50_20 | 50+ copies, return > 20% (stricter live bar) | research | 8.0 | 641 | 0.36 | -6.7 | 5.9 | 23 | 5/8 |  |
| ret_30 | Old scout: return > 30% (10+ copies) | retired | 36.9 | 1028 | -0.72 | -7.0 | 5.7 | -74 | 4/8 | +16.6% intl; -4.6% in wide US pool |
| clv_2c | CLV scout: avg CLV > 2c on 10+ copies | live (clv_usgate pool) | 11.4 | 318 | -4.16 | -8.8 | 0.6 | -132 | 2/8 | +9.0% intl walk-forward; -2.3% on US prices |
| bar_30_4_clv0 | 30+ copies, > 4%, CLV >= 0 | rejected | 29.1 | 2112 | 0.08 | -4.3 | 4.5 | 17 | 4/8 | +0.8% |
| millionaires_like | Millionaires scout minus the $250k all-time filter: 30+, > 3%, CLV >= 0 | live (millionaires_usgate pool) | 31.1 | 2253 | 0.24 | -4.2 | 4.8 | 55 | 5/8 | not walk-forward tested |
| net_clv_1c | Net CLV (CLV - fee - delay) > 1c and return > 0 (10+ copies) | not built | 2.1 | 85 | -0.46 | -14.5 | 14.9 | -4 | 4/8 | +5.1% [-1.0, +11.9] intl |
| live_look30 | Live bar on a 30-day lookback | research | 14.4 | 1746 | 1.32 | -3.6 | 7.1 | 231 | 5/8 | 30/4 on 30d: -0.3% |
| live_look90 | Live bar on a 90-day lookback | research | 24.5 | 1914 | 0.96 | -5.1 | 6.1 | 184 | 4/8 | 30/4 on 90d: -1.6% |
| live_no_skip15 | Live traders, without the 15-min pre-game skip | rejected | 21.2 | 2046 | 1.47 | -2.3 | 4.5 | 300 | 5/8 | last 15 min -4.6% vs -1.1% |
| live_skip60 | Live traders, skip the last 60 min before the game | research | 21.2 | 1423 | 4.88 | 1.0 | 9.0 | 695 | 6/8 |  |
| live_50_65c | Live traders, only 50-65c entries | research book | 21.2 | 1136 | 1.04 | -3.5 | 4.9 | 118 | 5/8 | 50-65c -0.5% vs <50c -8%, 65c+ -12% (intl) |
| live_pause50_0 | Live + pause a trader while last 50 copies < 0% | shadow-logged | 21.2 | 1454 | 3.25 | -0.5 | 7.2 | 473 | 6/8 | +6.83% vs +4.95% never-pause (180d, look-ahead pool) |
| live_pause50_m5 | Live + pause while last 50 copies < -5% | shadow-logged | 21.2 | 1603 | 2.88 | -1.1 | 6.8 | 462 | 5/8 | +6.36% |
| live_delay60 | Live, copying 60s after the trader instead of 30s | check | 21.5 | 1840 | 2.78 | -0.5 | 6.0 | 511 | 5/8 | no difference at 1s vs 30-120s |

## How many traders to follow

| id | what | status | traders_wk | bets | roi | lo90 | hi90 | pnl10 | green | prior |
|---|---|---|---|---|---|---|---|---|---|---|
| live_top_all | Live bar, follow everyone who passes | follow-count | 21.2 | 1806 | 1.72 | -2.0 | 5.3 | 311 | 4/8 |  |
| live_top3_ret | Live bar, top 3 by 60d return | follow-count | 3.0 | 201 | -11.99 | -26.0 | 5.6 | -241 | 3/8 |  |
| live_top5_ret | Live bar, top 5 by 60d return | follow-count | 5.0 | 427 | 0.54 | -7.6 | 9.9 | 23 | 5/8 |  |
| live_top8_ret | Live bar, top 8 by 60d return | follow-count | 8.0 | 741 | 1.18 | -4.0 | 5.9 | 88 | 5/8 |  |
| live_top10_ret | Live bar, top 10 by 60d return | follow-count | 9.9 | 940 | 4.66 | -0.4 | 8.8 | 438 | 7/8 |  |
| live_top12_ret | Live bar, top 12 by 60d return | follow-count | 11.6 | 1022 | 4.21 | -0.5 | 8.3 | 431 | 7/8 |  |
| live_top15_ret | Live bar, top 15 by 60d return | follow-count | 13.9 | 1207 | 3.33 | -1.3 | 7.1 | 402 | 6/8 |  |
| live_top20_ret | Live bar, top 20 by 60d return | follow-count | 17.4 | 1566 | 2.45 | -2.8 | 6.8 | 384 | 4/8 |  |
| live_top3_shrunk | Live bar, top 3 by shrunk 60d return | follow-count | 3.0 | 274 | -2.76 | -13.1 | 4.7 | -76 | 3/8 |  |
| live_top5_shrunk | Live bar, top 5 by shrunk 60d return | follow-count | 5.0 | 466 | -5.8 | -12.5 | 1.8 | -270 | 3/8 |  |
| live_top8_shrunk | Live bar, top 8 by shrunk 60d return | follow-count | 8.0 | 845 | 2.74 | -2.5 | 7.1 | 232 | 6/8 |  |
| live_top10_shrunk | Live bar, top 10 by shrunk 60d return | follow-count | 9.9 | 1103 | 2.8 | -2.3 | 6.8 | 309 | 6/8 |  |
| live_top12_shrunk | Live bar, top 12 by shrunk 60d return | follow-count | 11.6 | 1287 | 3.14 | -1.4 | 6.6 | 404 | 6/8 |  |
| live_top15_shrunk | Live bar, top 15 by shrunk 60d return | follow-count | 13.9 | 1474 | 2.91 | -0.9 | 6.1 | 429 | 6/8 |  |
| live_top20_shrunk | Live bar, top 20 by shrunk 60d return | follow-count | 17.4 | 1639 | 2.37 | -1.3 | 5.7 | 389 | 5/8 |  |
| live_top3_n | Live bar, top 3 by most copies | follow-count | 3.0 | 566 | 5.68 | 0.8 | 10.8 | 322 | 5/8 |  |
| live_top5_n | Live bar, top 5 by most copies | follow-count | 5.0 | 843 | 4.8 | -0.1 | 9.6 | 404 | 6/8 |  |
| live_top8_n | Live bar, top 8 by most copies | follow-count | 8.0 | 1034 | 0.09 | -6.0 | 5.7 | 9 | 5/8 |  |
| live_top10_n | Live bar, top 10 by most copies | follow-count | 9.9 | 1215 | 0.69 | -4.1 | 5.3 | 83 | 4/8 |  |
| live_top12_n | Live bar, top 12 by most copies | follow-count | 11.6 | 1308 | 1.46 | -3.0 | 5.8 | 191 | 4/8 |  |
| live_top15_n | Live bar, top 15 by most copies | follow-count | 13.9 | 1471 | 1.99 | -1.9 | 5.3 | 293 | 5/8 |  |
| live_top20_n | Live bar, top 20 by most copies | follow-count | 17.4 | 1681 | 0.71 | -2.9 | 4.4 | 119 | 4/8 |  |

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
