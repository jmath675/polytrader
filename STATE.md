# State
_Updated 2026-12-22. Where things stand now, not a log. Test numbers live in `ideas.csv`: point to the row name, don't copy it here._

## Live now
- **Real money is on**, Polymarket US, $2,000 bankroll, **$15 flat** a bet. Limits and kill switch: `GO_LIVE.md`.
- **Who we copy:** top 5 traders by shrunk 60-day return, 50+ copies, > 10%. Re-picked weekly by the scouts (US scout skips wallets with 3,000+ entries in 60 days).
- **Which bets:** trades they took themselves, pre-game, 15-85c, not in the last 15 min, US ask at or below their price.
- **Off:** NBA moneyline favourites (`state/sectors.json`).
- **Backtest of the live rule:** +5.7% a bet at one bet a game, 13 months, but only +2.4% without its 10 best bets, mostly NBA longshots last winter. Halves +8.4% / +2.6%. No API rebate assumed. Moving the re-pick day averages +3.8% (+0.4% to +6.3%): plan on about +4% (`audit_repick_day`). Steadier: top 5 trader x sport pairs, +6.1% on any day.
## On paper
- `agree_dollars`: live traders only in their top-10 sports, stake follows their dollars (5x cap). Best lead, found after many looks: judge it on new bets only, at 100+ settled.
- `slices_usgate` (top 10 trader x sport slices), `conviction_live` (stake sized by the trader's bet; 13-month replay: no real gain, `own_size_walkforward`), `experts` (podcast picks; Dec 13 episode missing). Early cash-outs are only logged (`state/cashout.csv`).
- `model_bets` (hourly): 6 NFL rules plus old and new CBB model on early spreads (`cbb_early`, `cbb_early_v3`). Totals: `state/model_summary.csv`.
  Early CBB books are often 20c+ wide, so judge by the `_bettable` rows. NFL wind + returners + lookahead: 55.1% on 430 (2021-26), but 19 of 39 this season.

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
- **Repo layout (Dec 22):** bet following = `polytrader/` + `backtest/`, sports modeling = `models/`, code both use = `shared/`.

## Next
- **Early February:** review `state/model_summary.csv`, keep only rules still at about 52% or better, then decide on real money.
- **Same time**, rerun `models/cbb/tests/book_weights.py` (lag test had 118 games), `cbb_us.py` (same folder), `nfl_thin.py`, `nfl_streaks.py` (`models/nfl/tests/`). **2026 NFL games from week 16 on are reserved as unseen: don't fit or pick rules on them.**
  Keep first-half team totals, catch-rate-hot receptions unders (+12.3c on 100) and model spreads 3+ points off 5 days out (+7.7c on 44) only if they still pay. Retrain `price_moves.py` at about 160 games of real books.
- **October 2027:** change season 2027 to 2028 in `models/cbb/` and `cbb-model.yml`, then check the ESPN roster pages show the new teams.

## Known issues
- Backtest data and trader scores before the Dec 22 rebuild miss a third of NBA games and 41% of NHL (`audit_missing_games`). Re-check the live rule and `agree_dollars` after it. Nothing alerts when real bets stop (Dec 21-22: a day with none went unnoticed).
- Real bets do not mirror a trader's sells once that trader leaves the top 5 (they hold to settlement).
- The 13-month backtest data has no closing line, so CLV rules can't be replayed. Copy rows in `ideas.csv` from before `fake_asks` (Dec 22) include fake cheap prices.
- Saved international CBB spread lines leak results (`cbb_volume_leak`), so don't trust `cbb_early_lines` 55.2%.
