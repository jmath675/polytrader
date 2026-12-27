# State
_Updated 2026-12-27. Where things stand now, not a log. Test numbers live in `ideas.csv`: point to the row name, don't copy it here._

## Live now
- **Real copying is off (Dec 24, Josh): paper only.** `NEW_REAL_BUYS` in `config.py`. Open real bets still follow sells and settle. Polymarket US account limits and kill switch: `GO_LIVE.md`.
- **The old live rule, now on paper:** `pairs_usgate`, the 5 best trader + sport pairs over 120 days (50+ copies, > 5%, shrunk return), one bet a game, re-picked weekly into `state/scout_pairs.json`.
- **Which bets:** trades they took themselves, pre-game, 15-85c, not in the last 15 min, US ask at or below their price.
- **Off:** NBA moneyline favourites (`state/sectors.json`).
- **Dec 23 audit: the maths is right, the edge is not there.** The +5.0% rebuilds exactly, but no-skill luck gets that close 1 time in 8 (`no_skill_check`), and the picks gain 0.3c on the closing price against a 1.5c fee, about -3% a bet (`live_rule_vs_close`). Bigger stakes, the trader's bet size and year-one winners add nothing after the fee (`unit_size`, `trader_size_groups`, `year_one_winners`).
- **Judge every copy rule by the closing price from now on**, not by profit: it settles in weeks, profit needs years.
## On paper
- **Best lead (Dec 27): `gap_usgate` paper book** (`polytrader/gap_model.py`): top 150 bettors' moneylines while the US price lags theirs, half-Kelly stakes on $2,000 (3% a game, 15% a day). Model file `state/gap_model.json`, rewritten Tuesdays. A no-model version does about as well (`simple_top25_1c`). **Judge both on the "AFTER DEC 21" lines in `state/blank_page.txt` at 300+ bets**; drop them if they don't beat the close.
- `sports_usgate`, `both_usgate` (Dec 23): top 5 per sport skipping weak sports, and that plus the 5 pairs with no double bets. Fair backtest +3.5%, +4.7%, thin recent half (`sport_gate`, `both_rules`).
- `close_usgate` (Dec 24, Josh): the 5 pairs that beat the closing price by most, more than the fee on 50+ copies, picks in `state/scout_close.json`. Backtest: gains by the close, loses in real results (`clv_vs_profit_picks`). **Judge it and `sports_usgate` on bets after Dec 21 only.**
- Sector pause (Dec 24, Josh): every winning trader + sector pair, paused while its sector's last 100 bets lose (`backtest/sector_pause.py`). Scored Tuesdays from saved data into `state/sector_pause.csv`, not by the bot. **Judge at 300+ bets after Dec 21: must gain by the closing price and beat never pausing.**
- `agree_dollars`: the old live top 5 only in their top-10 sports, stake follows their dollars (5x cap). Best lead, found after many looks: judge it on new bets only, at 100+ settled.
- `slices_usgate` (top 10 trader x sport slices), `conviction_live` (stake sized by the trader's bet; 13-month replay: no real gain, `own_size_walkforward`), `experts` (podcast picks; Dec 13 episode missing). Early cash-outs are only logged (`state/cashout.csv`).
- `model_bets` (hourly): 7 NFL rules (`nfl_special`, special teams, added for week 16) plus old and new CBB model on early spreads (`cbb_early`, `cbb_early_v3`). Totals: `state/model_summary.csv`.
  Early CBB books are often 20c+ wide, so judge by the `_bettable` rows. NFL wind + returners + lookahead: 55.1% on 430 (2021-26), but 24 of 52 in 2026 through week 15 (`nfl_2026_replay`).
- **Reverse-engineered the live 5 (Dec 24):** no rule behind their picks pays (`trader_models`). K00ldr4g0n is a market maker: the edge is buying 1c under the market with resting orders, which a delayed copy can't get (`trader_fill_quality`). Same on 1,161 traders: rules describe them, but neither following nor fading beats luck (`trader_models_wide`).
- **Blank-page rule (Dec 25): no edge.** Bettor skill is real and lasts, but is worth less than our costs, in every sport (`blank_page`, `blank_page_by_sport`). The NBA-only pass was a look-ahead bug. Cheaper entry is the main open route. A hindsight-picked group (top bettor in NBA moneyline, CBB moneyline, MLB totals; `blank_page_sectors`) is a paper lead: judge its "AFTER DEC 21" line at 300+ bets. New bets are still scored Tuesdays into `state/blank_page.txt`.
- **Resting orders fail too (Dec 25):** posting at the best bid cuts the cost from 1.7c to about 0.2c a bet, but the orders that fill are the worse bets (`resting_orders`). Buying only tight books or after a price drop loses (`tight_book_*`, `price_drop_*`).
- **Tested, don't retry:** sector leans (NBA unders and so on) and a bigger trader pool both made copies worse (`sector_leans_big_pool`). **Fading anything loses too** (Dec 24, real other-side prices): steady losers, the top traders, all 38 leans, every past strategy (`fade_*` rows; fade columns in `strategies.csv`). Top 5 per bet type is unclear. Splitting every profitable trader by sector fails too, as one pool or as a list per sector (`sector_pairs_all`). Pausing a cold sector only gets it to about breakeven (`sector_pause`), and season phase doesn't explain the drop (`season_phase`).
- **Dashboard (Dec 24):** Traders tab = every bet of the top 20 (the 5 `pairs_usgate` pairs, then scout return). Extended tab = ROI by sport, price, closing edge and month.

## Models (reference only: none has a proven edge on the closing line or Polymarket US prices)
| Model | Spread miss (close) | Total miss (close) | Code, output |
|---|---|---|---|
| NFL, 2020-26 | 9.91 (9.72) | 10.43 (10.32) | `models/nfl/predict.py`, `state/nfl_preds.csv` |
| CBB v3, 2024-27 | 9.03, honest ~9.04 (8.90) | 13.37 this season (13.19) | `models/cbb/v3.py`, `state/cbb_preds.csv` |
| NBA, 2024-26 | 10.82 (10.70) | 14.66 (14.29) | `models/nba/predict.py`, `state/nba_preds.csv` |

- **Already covered, don't retest:** every input in the NFL and CBB models (`nfl_challenge`, `cbb_ablation`), all variables at once (`nfl_all_in`, `cbb_all_in`),
  line-based inputs, other weather inputs, coach/QB/division/streak spots, other books' prices, Kalshi, first-half ratings, injuries by position,
  model confidence and strongest-pick rules (`model_confidence`, until new seasons or new data), 8 NBA indicators, 4 of them on props (`nba_*` rows, `models/nba/tests/nba_indicators.py`).
- NBA injury news: price moves inside a minute, so skip it without a feed that trades in seconds (`nba_news_fast`).
- **Thin markets:** displayed Polymarket US prices can be 0.01-share orders. Treat any thin-market result from `us_prices` as unproven until `data/nfl/real_books.csv` (long_15 / short_15) confirms it.
- **Unproven leads:** `nfl_weather_unders`, `nfl_special_teams`, `nfl_fade_rush_mismatch`, `nfl_us_1h_team_totals`, `nfl_us_hot_catch_rate_under`, `nfl_us_early_spreads_v2`, `nfl_us_half_full` (recheck on real books only), `sector_nba_ml_dog`.

## Next
- **Early February:** review `state/model_summary.csv`, keep only rules still at about 52% or better, then decide on real money.
- **Same time**, rerun `models/cbb/tests/book_weights.py` (lag test had 118 games), `cbb_us.py` (same folder), `nfl_thin.py`, `nfl_streaks.py` (`models/nfl/tests/`). **2026 NFL games from week 16 on are reserved as unseen: don't fit or pick rules on them.**
  Keep first-half team totals, catch-rate-hot receptions unders (+12.3c on 100) and model spreads 3+ points off 5 days out (+7.7c on 44) only if they still pay. Retrain `price_moves.py` at about 160 games of real books.
- **October 2027:** change season 2027 to 2028 in `models/cbb/` and `cbb-model.yml`, then check the ESPN roster pages show the new teams.

## Known issues
- **Backtest file leaked survivors until Dec 27** (`audit_pool_survivors`), fixed in `engine.known_since`. New scripts that read the raw file must use it; `slices.py`, `extended.py` (dashboard Extended tab), `leans.py`, `pick_traders.py` don't yet.
- Bot speed: cycles went from 5 min to 30s on Dec 27. The taker check still takes 90s+, which `gap_usgate` handles by checking the price twice. Paper sells in other books still use international prices, not US.
- Backtest data and trader scores before the Dec 22 rebuild miss a third of NBA games and 41% of NHL (`audit_missing_games`). Nothing alerts when real bets stop (Dec 21-22: a day with none went unnoticed).
- `scout_us.json` was scored before `scout_fake_asks` (Dec 22), so its returns still count a few fake cheap asks until its Monday run. Top 5 rescored without them: no change except primm out, ch27er in (Dec 23).
- **Unseen-data check failed (Dec 23):** the 5 pairs, top 10 pairs and per-sport rules all broke even on 13 earlier months (`unseen_data_check`). A new copy rule must pass there (`us_copies_intl.csv.gz`) and on the wide file.
- **Every strategy retested (Dec 24):** `strategies.csv` marks each one retested or not, with its ROI. 0 of 89 copy strategies pass, HomeRunHazard at US prices included. 26 model tests rerun, none pass at a price we can bet.
- **Closing-price picks (Dec 24):** they keep beating the close (about 1% a bet after the fee), but real results are break-even, so they fail the bar (`clv_vs_profit_picks`). The live rule loses 3% a bet by the close. Now on paper as `close_usgate`.
- Saved international CBB spread lines leak results (`cbb_volume_leak`), so don't trust `cbb_early_lines` 55.2%.
