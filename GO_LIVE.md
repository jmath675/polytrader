# Going live with real money

The real-money path is built and runs as a **dry run**: every live-book copy is priced on the live Polymarket US
order book and recorded in the `real_dry` book (Testing tab) and `state/live/orders.csv`. No order is sent until
you do steps 1-6 yourself. Claude never sets the live switch or handles your keys.

## What it does (`polytrader/live_orders.py`)
- Copies only the live books' BUYs that pass the US price gate: one **limit, immediate-or-cancel** order at the
  trader's price or better. Nothing ever rests on the book. Trader sells are mirrored the same way,
  until our bet closes, even if that trader is no longer picked.
- One real position per game (never both sides, never the same bet twice).
- Every live order is previewed first, sent once with an `Idempotency-Key`, and **never retried**.
- Logs every decision to `state/live/orders.csv` with the paper US price next to the real fill (`slip_c`).
  `python -m polytrader.live_orders` prints the fill rate and average slippage, dry and live.
- The dashboard's **Live** tab shows only the `real` book (real orders). Everything else is **Testing**.

## Limits (`config.REAL`, change any number there)
| Limit | Value |
|---|---|
| Bankroll | $2,000 |
| Stake per copy (fee included) | $15 flat (conviction sizing runs as the `conviction_live` research book) |
| Max cost of one order | $18 |
| New buys per UTC day | $450, 40 orders |
| All open real bets | $900 |
| Daily loss stop (no new buys rest of day; bot's realized P&L only, manual trades ignored) | $150 |
| Account floor (sets STOP) | $1,600 |
| Gap between orders | 2 s |

Day spend is saved to `state/live/ledger.json` **before** each order goes out, so a crash or restart can't reset it.

## Weekly re-pick strategy (Dec 25, off until Josh says yes)
Runs in its own process. Before turning `NEW_REAL_BUYS` back on next to it, add a lock on `ledger.json` shared by both processes.
Own switch `REPICK_REAL` and own limits `REPICK` in `config.py`: $10 a bet at the US ask, one bet a game, held to the end.
It can lose **$200 in total**, open bets included. Once no $10 bet fits, it stays off until `REPICK["restart"]` is raised by 1
(Josh's OK). `NEW_REAL_BUYS` does not touch it, and it does not touch the old copy bets. The STOP file and account floor stop both.

## Kill switch
**Off since Dec 24:** `NEW_REAL_BUYS = False` in `polytrader/config.py` stops new buys, while open bets still follow sells and settle.
Create the file `state/live/STOP` (GitHub → Add file → Create new file, any text). Every order stops on the next
cycle. The code also creates it on its own after a timeout/5xx on an order (outcome unknown), a 401/403, or when
the account drops below the floor. Check the account in the app, then delete the file to resume.
Turning the `POLYMARKET_LIVE_TRADING` variable off (step 6) also stops real orders and goes back to dry run.

## Your checklist (about 30 min plus KYC wait)
1. **Account:** Polymarket US app → sign up and finish identity verification (KYC). Note how you signed in
   (Apple/Google/email) and always use the same method.
2. **Fund it:** deposit the bankroll ($2,000 by default) in the app.
3. **API key:** https://polymarket.us/developer → Create API Key. Copy the Key ID and the Secret Key (shown once).
   Don't paste them in chat or any file.
4. **GitHub secrets:** repo → Settings → Secrets and variables → Actions → New repository secret:
   `POLYMARKET_KEY_ID` and `POLYMARKET_SECRET_KEY`.
5. **Wire them into the cycle:** in `.github/workflows/run.yml`, add these three lines under the cycle step's
   existing `env:`:
   ```yaml
             POLYMARKET_LIVE_TRADING: ${{ vars.POLYMARKET_LIVE_TRADING }}
             POLYMARKET_KEY_ID: ${{ secrets.POLYMARKET_KEY_ID }}
             POLYMARKET_SECRET_KEY: ${{ secrets.POLYMARKET_SECRET_KEY }}
   ```
6. **Flip the switch:** Settings → Secrets and variables → Actions → **Variables** → New variable
   `POLYMARKET_LIVE_TRADING` = `1`. Set it to `0` (or delete it) to go back to dry run.

## Before step 6, worth knowing
- **The repo is public.** Real orders, fills and the `real` book would be visible to anyone. Keys stay secret
  either way. A private repo would stop that but uses paid Actions minutes for the always-on cycle.
- **Thursday 6-8 am ET maintenance:** previews fail, so orders are skipped (not retried) during it.
- **API rebate:** the 70% API taker rebate ends Dec 31. All numbers already assume no rebate.
- **Edge is thin:** expect low single digits per bet; the +6.5% backtest of the capped set was not out of sample.
  Watch the dry-run slippage (`slip_c`) for a few days first: if it averages above ~1c, the edge is likely gone.
- First live day: consider lowering `max_day_usd` to $50 to check fills end to end.
