"""All tunable settings in one place."""
import os

from shared import US_TAKER_FEE  # noqa: F401  (used as C.US_TAKER_FEE)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")

# --- Copying (run.py, every ~5 min) ---
MIN_ENTRY_PRICE = 0.15
MAX_ENTRY_PRICE = 0.85
MAX_SLIPPAGE = 0.02                 # we buy at most 2c above the trader's fill
MAX_PRICE_DROP = 0.03               # if the price already fell >3c below their fill, news moved it: skip
MAX_TRADE_AGE_MIN = 20              # never copy a trade we only noticed this late (e.g. after an outage)
FALLBACK_EXIT_SLIPPAGE = 0.02

# Paper books. Each runs independently with its own cash.
MAKER_ORDER_TTL_MIN = 30            # resting limit order at the trader's price expires after this

# --- Polymarket US terms (where real bets will be placed) ---
# Only copy bets whose market is also listed on Polymarket US, and charge the US API taker fee
# (0.0695 x price x (1 - price) per contract, every market). The 70% API rebate through Dec 31, 2026
# is deliberately ignored so results don't depend on a promotion.
US_MODE = True


# Paper books. Books dropped Dec 27 (Josh: "I want to start clean") hold their open bets to settlement.
# A book is a dict of the options run.handle reads; earlier ones are in git history before that date.
# Dec 28 (Josh: "put 1,2,3 all into live betting", flat bets): each is also a test in backtest/ideas/. They copy a bettor's first taken buy of an
# outcome as soon as we see it, when their record in that sport is above min_record cents and the US ask is 1c+ (gap: 2c+) under their price.
_RECORD = {"start_cash": 10000.0, "stake": 15.0, "mode": "taker", "source": "records", "us_price_gate": True, "max_under": 0.05 + 1e-9,
           "taker_only": True, "pregame_only": True, "min_minutes_before": 7, "sports_only": True, "one_per_game": True}
BOOKS = {"top_record": {**_RECORD, "min_record": 1.0, "us_price_tolerance": -0.01},
         "early_bets": {**_RECORD, "min_record": 0.5, "us_price_tolerance": -0.01, "min_hours_before": 24},
         "price_gap": {**_RECORD, "min_record": 0.6, "us_price_tolerance": -0.02}}
RECORDS_MAX_AGE_D = 15   # bettor records refresh on Tuesdays; two missed weeks = copy nobody
POLL_S = 300             # backup poll of every bettor's trades; the live feed is the fast path
SLICE_SOURCES = ("scout_slices", "scout_pairs", "scout_sports", "scout_both", "scout_close")
LIVE_BOOKS = {"top_record": "Best records: 1c+ past edge, US price 1c+ cheaper", "early_bets": "24+ hours before the game, US price 1c+ cheaper",
              "price_gap": "US price 2c+ cheaper"}   # only bet real money while NEW_REAL_BUYS is True. Books whose bets are copied with real money: name -> why
# Dec 24 (user chose "Stop real copying, paper only"): False = no new real or dry-run buys. Open real bets still follow their
# trader's sells and settle.
# Dec 28 (Josh: "add all and make the strategies live"): on again, for the three books above.
NEW_REAL_BUYS = True
# Dec 15: real-money copies of the live books on Polymarket US (polytrader/live_orders.py). Dry run unless the
# workflow sets POLYMARKET_LIVE_TRADING=1. Bankroll is the user's Dec 4 plan; the caps are hard limits checked per order.
REAL = {
    "bankroll": 2000,       # USD in the Polymarket US account
    "stake": 15,            # flat USD per copy, fee included (Dec 15 user: flat; Dec 21 user: $10 -> $15)
    "max_order_usd": 18,    # no single order may cost more (price x qty + max fee)
    "max_day_usd": 450,     # total new buys per UTC day
    "max_orders_day": 40,
    "max_open_usd": 900,    # cost of all open real bets
    "day_loss_stop": 150,   # no new buys after the bot's realized P&L drops this much since the day's first order (manual trades ignored)
    "strategy_stop": 300,   # REAL (Dec 28 user): a strategy whose closed real bets are down this much in total buys no more until Josh says so
    "slip_bets": 20,        # REAL (Dec 28 user), health monitor: once the last 20 real buys cost on average more than...
    "slip_max_c": 1.0,      # ...1c above the US price the bot saw when it chose them, set the STOP file. 20 new buys before it judges again
    "floor": 1600,          # account value below this sets the STOP file (needs a human to restart)
    "min_gap_s": 2,         # seconds between orders
}


def _pair_scores():
    import json
    try:
        with open(os.path.join(STATE, "scout_pairs.json")) as f:
            return {x["name"]: x["ret"] for x in json.load(f)["slices"]}
    except (OSError, ValueError, KeyError):
        return {}   # no picks, no real bets


LIVE_SCORES = _pair_scores()
LIVE_TRADERS = set(LIVE_SCORES)
# Dec 10 (user chose "3-pt gap, 25% loss cap"): never hold both sides of a game across the live books.
# On a conflict, follow the kept trader with the better copy ROI in that sport and market type (polytrader/conflict.py).
CONFLICT_RULE = {
    "min_gap": 0.03,      # switch only if the newcomer's shrunk ROI is 3+ points higher
    "max_loss": 0.25,     # ...and selling what we hold loses no more than 25% of its cost
    "min_bets": 20,       # the newcomer needs 20+ settled copies in that sport and market type to win a switch
    "prior_bets": 20,     # shrink each score toward 0 with 20 phantom $10 bets
    # where each kept trader's every copy is recorded (taker, no extra filters), used for the scores
    "score_books": {"HomeRunHazard": "homerunhazard", "VeryLucky888": "millionaires", "primm": "millionaires",
                    "SimpleTony": "clv_tryout", "lukibazdonauki754": "clv_tryout"},
}
OUT_REASONS = {"experts": "Paper: podcast picks."}

# Dec 7 (user): dropped from every book (catalogue: -34% over 95 bets, losing in every timing window).
DROPPED_WALLETS = {"0xe47c09fc713a466b73f8776c26008c4fe38ce31a"}  # bigbigrocket1
