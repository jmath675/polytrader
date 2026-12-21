# State

_Updated 2026-12-21. One page. Overwrite stale lines, don't append a log._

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
- `experts`: podcast picks.

## Open
- PR 38: college basketball model trust, paper only, no signal found.

## Next
- Josh picks the next step now that the handoff, ledger and idea queue exist.

## Known issues
- `daily-digest` has failed or timed out almost every day since Dec 12, so its email is not going out. The cycle job writes `reports/` anyway.
- The 13-month backtest data has no closing line, so CLV rules can't be replayed.
