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


# Paper books. Dec 27 (Josh: "clean up all that clutter"): 34 books that failed their retest (strategies.csv) are gone. Their open bets
# still settle from state/portfolio.json. Old definitions: git history before Dec 27.
BOOKS = {
    # Dec 15 (user chose "Add paper book"): top 10 trader x sport slices from the --us scout (state/scout_slices.json),
    # same live filters (US gate, taken trades, pre-game, 15-min skip). Research only; frozen rule, review after 8-12 weeks.
    "slices_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_slices", "us_price_gate": True,
                      "skip_in_game": True, "skip_if_other_side": True, "taker_only": True, "min_minutes_before": 15},
}
# Dec 23 (user asked to track both): the 5 best trader + sport pairs over 120 days, the top 5 per sport skipping sports
# where nobody scores 10%+, and both together. One bet a game, so the combined book never bets a duplicate (scout.py --pairs).
# Backtest on the wide pool: +5.0%, +3.5%, combined +4.7% (ideas.csv wide_pool_rules, sport_gate, both_rules).
SLICE_SOURCES = ("scout_slices", "scout_pairs", "scout_sports", "scout_both", "scout_close")
# close (Dec 24, user chose it): the 5 pairs that beat the closing price by most. Paper only (ideas.csv clv_vs_profit_picks).
for _s in ("pairs", "sports", "both", "close"):   # max_under: the backtest dropped asks 5c+ under the trader's price
    BOOKS[f"{_s}_usgate"] = {**BOOKS["slices_usgate"], "source": f"scout_{_s}", "pregame_only": True, "sports_only": True,
                             "one_per_game": True, "max_under": 0.05 + 1e-9}
# Dec 27 (user: "build it paper only"): skilled traders' moneylines when the US price lags, polytrader/gap_model.py. Stake is the
# model's (half Kelly on $2,000), so "stake" is unused. Never add it to LIVE_BOOKS before 300+ bets after Dec 21 beat the close.
BOOKS["gap_usgate"] = {"start_cash": 2_000.0, "stake": 10.0, "mode": "taker", "source": "gap_model", "gap_model": True, "taker_only": True,
                       "sports_only": True, "pregame_only": True, "min_minutes_before": 15, "max_under": 0.05 + 1e-9,
                       "skip_if_other_side": True, "one_per_game": True, "hold": True}
# Dec 23 (user chose "Switch to the 5 pairs at $15"): real money copies the pairs book instead of the top 5 traders on 60 days.
# Wide pool, 13 months: +5.0% [-1.2, +11.4] vs +2.4%, worst drop $527 vs $772. Not a proven edge (ideas.csv wide_pool_rules).
LIVE_BOOKS = {"pairs_usgate": "Top 5 trader + sport pairs on a 120-day record. Backtest +5.0% a bet, last six months +1.0%. Paper only since Dec 24."}
# Dec 24 (user chose "Stop real copying, paper only"): False = no new real or dry-run buys. Open real bets still follow their
# trader's sells and settle. 0 of 89 copy strategies held up on both data sets (strategies.csv).
NEW_REAL_BUYS = False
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
    "floor": 1600,          # account value below this sets the STOP file (needs a human to restart)
    "min_gap_s": 2,         # seconds between orders
}
# What "the current strategy" means on the dashboard: the live books under today's rules, compared with the backtest
# that justified them (RESEARCH_LOG Dec 10, takentrades on real US prices, conflict rule on).
CURRENT_STRATEGY = {
    "since_utc": "2026-12-23 19:30",   # the 120-day pairs went live
    "rules": "Top 5 trader + sport pairs on a 120-day record, trades they took themselves, one bet a game",
    "backtest": {"roi": 0.050, "lo": -0.012, "hi": 0.114, "ci": "90%", "bets": 717, "pnl": 535,
                 "span": "Dec 2025 to Dec 2026 (53 weeks)", "how": "real Polymarket US prices, $15 bets"},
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
OUT_REASONS = {
    "gap_usgate": "Paper (Dec 27): skilled traders' moneylines while the US price lags, stake by predicted edge. Judge at 300+ bets by the closing price.",
    "close_usgate": "Paper (Dec 24): the 5 trader + sport pairs that beat the closing price by most. Backtest: +1.5% a bet if the close is right, -2.7% in real results.",
    "slices_usgate": "Paper (Dec 15): top 10 trader x sport slices on US copy return.",
    "sports_usgate": "Paper (Dec 23): the top 5 pairs per sport, skipping weak sports.",
    "both_usgate": "Paper (Dec 23): the 5 pairs plus the per-sport picks, one bet a game.",
    "experts": "Paper: podcast picks.",
}

# Dec 7 (user): dropped from every book (catalogue: -34% over 95 bets, losing in every timing window).
DROPPED_WALLETS = {"0xe47c09fc713a466b73f8776c26008c4fe38ce31a"}  # bigbigrocket1
