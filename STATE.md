# State
_Updated 2026-12-22. One page. Overwrite stale lines, don't append a log._
## Live now
- **Real money is on**, Polymarket US, $2,000 bankroll, **$15 flat** a bet (raised from $10 on Dec 21).
  Limits and kill switch: `GO_LIVE.md`.
- **Who we copy:** top 5 traders by shrunk 60-day return, 50+ copies, > 10%. Re-picked weekly by the scouts.
- **Which bets:** trades they took themselves, pre-game, 15-85c, not in the last 15 min, US ask at or below their price.
- **Off:** NBA moneyline favourites (`state/sectors.json`).
- **Backtest of the live rule:** +5.5% a bet [+1.0, +10.4], 13 months. Fees assume no API rebate.
## Being tested on paper
- `slices_usgate`: top 10 trader x sport slices (backtest +7.8%).
- `conviction_live`: stake sized by how big the trader bet.
- Early cash-outs: logged to `state/cashout.csv`, nothing is sold.
- `experts`: podcast picks. Fixed and backfilled Dec 21, except the Dec 13 episode.
- `model_bets` (hourly job): CBB model on early spreads (`cbb_early` = old model, `cbb_early_v3` = new, tracked side by side), and 6 NFL rules (`nfl_weather` since Dec 22). Totals: `state/model_summary.csv` and the site's Models tab. Backtests: CBB 55.2% on 310 (24h out, but its line data leaks results, see `cbb_volume_leak`); NFL wind + returners + lookahead **55.1%** on 430 (2021-26), but 19 of 39 this season. Early CBB books are often 20c+ wide, so watch `cbb_early_bettable`.
- `nfl-model` job (twice a day, plus Sunday morning): expected NFL spread and total per game, `state/nfl_preds.csv` and the Models tab. Reference only.
  Since Dec 22 it also uses ratings from past closing lines: misses by **9.91** on spreads (was 10.00, close 9.72) and **10.43** on totals (was 10.56, close 10.32), 2020-26. Totals drop 3 points when rain/snow is forecast within a day of kickoff (Dec 22). Other weather inputs don't help, don't retest. Still no betting edge on the close. Starting QB = the one named in the nflverse schedule file, else the depth chart: 94 wrong starters since 2021 instead of 250, and most of the gain is in weeks 17+. In the last week it also takes 5 points off teams whose playoff seed is locked (first used in week 18, January).
- `cbb-model` job (daily): expected CBB spread and total per game, `state/cbb_preds.csv` and the Models tab. Since Dec 22 v3 also learns from past
  sportsbook closing lines: misses by 9.03 on spreads (was 9.07, close 8.90) and 13.35 on totals (close 13.00), 2024-27. Small schools are rated since Dec 22. Each input was challenged Dec 22 (`backtest/cbb_ablate.py`, `cbb_ablation`). The 9.03 uses full-season rosters; honest is ~9.04-9.05. Teams that haven't played yet get ESPN's listed roster (week-one miss 10.16 -> 9.85), and it runs from opening night. It beats sportsbook openers (~54% without broken openers),
  but **not Polymarket US prices**. The 24h-out spread lead (+5.2c on 174) is +1.5c on 298 (t 0.5) with the season's first two weeks included, so likely luck; still paper tracked as `cbb_early_v3`.
  Totals since Dec 22 also use recent form vs the line, a faster points rating, and pace, fouls, free throws, 3-point tries, rebounds and turnovers: miss **13.56** in 2025-26 (was 13.60, close 13.38) and **13.37** this season (was 13.46, close 13.19). Tested and flat: season drift, schedule spots, late fouling. Three inputs cut Dec 22 with no loss: players kept, a home edge relearned daily (now 3.0), and result vs closing total. Line-based inputs: `backtest/line_indicators.py`, don't retest.
- `nba-data` job (daily, hourly on game nights): NBA model from player ratings x expected minutes, `state/nba_preds.csv` and the Models tab. Reference only: misses by **10.82** on spreads (opener 10.95, close 10.70) and **14.66** on totals (close 14.29), 2024-26. No edge on the close. Polymarket US prices finish moving by the time the official injury report names a player, on moneylines and teammates' props, so don't chase that news (`nba_news_gap`, `nba_news_props`). Eight more NBA indicators (Dec 22, `backtest/nba_indicators.py`: rotation, absences, fatigue, 3-point luck, 4 prop angles): 0 of 13 tests pass, don't retest. Main lines cost 0.5c a side for $15 plus fee; props about 2-7c. Also saves `data/nba/us_prices/` and real books (`data/nba/books.csv`).
- `cbb-us-prices` job (daily): real Polymarket US prices for CBB spreads, totals, halves and team totals (`data/cbb/us_prices/`).
  `backtest/cbb_us.py` tests picks on them: no edge in 1,935 games.
- History: CBB from 2003 in `data/cbb/hist_*`, NFL from 1999 in `data/nfl/` (lists: top of `models/*/history.py`). Use it for new tests.
- `book-odds` job (daily): timestamped sportsbook line moves, CBB + NFL, free (`data/odds/`). Weighting books + CBB model: no edge on 1,355 games (`backtest/book_weights.py`). NFL and international Polymarket prices: same (`backtest/multi_source.py`). Kalshi matches Polymarket US within 0.5c, so it adds nothing.
- `nfl-us-prices` job (daily): real Polymarket US prices for every market of each 2026 NFL game, props and halves included
  (`data/nfl/us_prices/`). `backtest/nfl_thin.py` tests rules on them: 52 tried, 1 passed (first-half team totals, mostly weeks 1-2). A first-half ratings model (`backtest/nfl_halves.py`) and injuries weighted by position were tested Dec 22: neither helps, nothing changed in the live model. NBA injury news (Dec 22, `nba_news_fast`): reporters' free posts are too late too, most of a big jump happens inside one minute. Don't retest without a feed that trades in seconds.
- Price-move model (`backtest/price_moves.py`, Dec 22): learns which early prices move. CBB: moves are smaller than the cost. NFL: looked like +3.6c but the prices weren't for sale. **Displayed Polymarket US prices in thin markets can be 0.01-share orders**, so treat every thin-market result from `us_prices` as unproven. `nfl-real-books` job saves real books and the price for $15.
- NFL weather, home/road and team-stat angles (65 rules, `backtest/nfl_angles.py`): none pass every check. Best leads: `nfl_weather_unders` (59.1% since 2017; on day-ahead forecasts 54.4% on 169, paper tracked as `nfl_weather`) and `nfl_special_teams` (56.8%).
- NFL division, conference, rematch, coach, QB, matchup, big-play and streak spots: none pass, don't retest (`backtest/nfl_spots_people.csv`). Every model input was challenged and stays. Only lead: `nfl_fade_rush_mismatch`. All variables in one formula, learned weights, matchups and trees (`backtest/all_in.py`, Dec 22): no profit in either sport. NFL no better. CBB spread miss 9.08 -> 9.04, from past line surprises and missing players; box stats and matchups add nothing. Not in the live model.
## Next
- Early February: review `state/model_summary.csv`, keep only rules still at about 52% or better, then decide on real money.
- Same time: rerun `python backtest/book_weights.py` (its lag test had only 118 games), `python backtest/cbb_us.py`, `python backtest/nfl_thin.py` and `python backtest/nfl_streaks.py`; games from week 16 on are unseen. Keep first-half team totals and catch-rate-hot receptions unders (+12.3c on 100) only if they still pay. Same for the model's spreads 3+ points off 5 days out (+7.7c on 44).
- Before trusting any thin-market lead above: check `data/nfl/real_books.csv` (long_15 / short_15) against the displayed price. Retrain `price_moves.py` at about 160 games of real books.
- October 2027: change season 2027 to 2028 in `models/cbb/` and `cbb-model.yml`, then check the ESPN roster pages show the new teams.
## Known issues
- Night NFL games: Polymarket US dates the event a day earlier, so `run.us_match` misses them (`model_bets.us_ask` handles it).
- The 13-month backtest data has no closing line, so CLV rules can't be replayed.
