"""All tunable settings in one place."""
import os

from shared import US_TAKER_FEE  # noqa: F401  (used as C.US_TAKER_FEE)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")

# --- Trader selection (pick.py, weekly) ---
LOOKBACK_DAYS = 45
CANDIDATES_PER_BOARD = 300          # top N of the weekly and monthly overall boards
MIN_BETS = 20
MAX_BETS_PER_DAY = 30               # above this the per-bet edge is too thin to copy late
MIN_PCT_WEEKS_POSITIVE = 0.70
MIN_RETURN_ON_COST = 0.03
MAX_TOP1_SHARE = 0.50               # no single bet may be >50% of their profit
MAX_TRADERS = 20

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


# Dec 10 (user): research only. Traders from the US discovery scan (not in our pools) who beat the close by 2c+
# overall AND in these markets (20+ bets each). clv_strong copies them ONLY in these markets.
CLV_PINNED = {
    "0x04fbd55b0626add23661c448710a0194fcd25968": ("0x04fbd55b", ["cs2 moneyline"]),
    "0x19af615ae0679927f75a22f70ec6ce0521fe489c": ("uerri6", ["lol moneyline"]),
    "0x2c866881290c2197960f06448d3a236d9f20d939": ("ropetard", ["nba spread"]),
    "0x4278f7e5cb5f2d68d204d7403270c79cb07e0e92": ("0x4278f7e5", ["nba total"]),
    "0x52ed504e3c3c7cfceaa61dc4f23a6e29d79f8db7": ("Tys0n8686", ["nba moneyline", "unl moneyline"]),
    "0x54ac698b73ded7cba348bec6a8a9af0299ee47e6": ("gonnachangelater", ["cs2 moneyline"]),
    "0x54ce7dd357766fc3255645e55ef41edd51cc9f80": ("mde4life1986", ["cfb moneyline", "cfb spread", "cfb total"]),
    "0x8314fd1f002a4e9bbf4b5abb939e24949a4e0f1e": ("DanielsDixon", ["nba total"]),
    "0xa19df895ec6624b12d86ca3036648b85825f3909": ("7ViziCapitale", ["lol moneyline"]),
    "0xa8b380701d5bbc4442d02c9e6b9f0d6a9113aeb0": ("naturalbornchiller", ["mlb total"]),
    "0xa927cdfebebe4ba309386f12201f4fb0bccb8d9f": ("JabJabich", ["cs2 moneyline"]),
    "0xe9f5c75ee1ae1aae57bf8582e359913c795a3e7a": ("ImFaster", ["cfb spread", "nfl spread"]),
    "0xf163625aa894e79b73629926992e142b740eca34": ("newwman", ["lol moneyline"]),
}

BOOKS = {
    # Control: buy at market (taker fee, up to +2c) from the top-20 watchlist.
    "consistent": {"start_cash": 10_000.0, "stake": 100.0, "source": "watchlist", "mode": "taker"},
    # Same traders, but rest a limit buy at the trader's own price (maker: no fee, no slippage).
    "consistent_limit": {"start_cash": 10_000.0, "stake": 100.0, "source": "watchlist", "mode": "maker"},
    # Up to 50 passing traders, non-sports markets ending >7 days out only; limit orders.
    "nonsports_limit": {"start_cash": 10_000.0, "stake": 100.0, "source": "watchlist_all", "mode": "maker",
                        "exclude_categories": ["Sports"], "min_days_to_end": 7},
    # HomeRunHazard, filtered by the Nov 30 deep dive: pre-game fills only, skip markets where he
    # already holds the other side (hedging / market-making), and pause after his hot weeks.
    "hrh_filtered": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker",
                     "wallets": {"0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"},
                     "pregame_only": True, "skip_if_other_side": True, "hot_7d_pnl": 210_000},
    # Same filter, but 1.5x stake while his trailing 7-day P&L is negative (mean-reversion sizing).
    "hrh_filtered_scaled": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker",
                            "wallets": {"0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"},
                            "pregame_only": True, "skip_if_other_side": True, "hot_7d_pnl": 210_000,
                            "losing_week_mult": 1.5},
    # $1M+ all-time traders whose pre-game, one-sided entries beat copying costs Aug-Oct and held up
    # out of sample in Oct-Nov. Replayed on real minute prices (replay_prices.py), dropping traders whose
    # markets move too fast to copy (CandleHammerDrums, justdance, Sharky6999) or who lost (BreakTheBank).
    # Dec 1: aenews2 dropped (most winners moved >2c before we could copy). Dec 2: HomeRunHazard removed
    # (his volume drowned out the others; ~0 edge after costs). He is still tracked in the hrh_* books.
    # Dec 3 revamp (user: "I like how we're actively swapping out who we pick"): re-picked weekly by
    # `python -m polytrader.scout --millionaires` -> state/scout_millionaires.json. All-time $250k+ traders,
    # 30+ US-listed copies in 60 days at real prices, return > 3%, not losing to the closing line.
    # (Old fixed list primm, Kch-Temp, Tokor, 0xf705fa04, Car, lava-lava: only primm bets on US-listed markets.)
    "millionaires": {"bench": False, "slice_filter": True, "start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "skip_in_game": True,
                     "include_promoted": True, "skip_if_other_side": True, "source": "scout_millionaires"},
    # Dec 1 monthly-board scan (month_analysis.py): high copyable ROI on real-price replay, positive both
    # before and during Nov. Mostly politics/elections (BigRabbit, FakePolls, 0xa751) and CFB (lightotunnel35).
    "monthly_picks": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "skip_in_game": True,
                      "skip_if_other_side": True,
                      "wallets": {
                          "0xeb22f4735df6bd5d14e1b5fd10faefa7757d808a": "BigRabbit",
                          "0xeecca68c6ba447d104fe8945aa143344dd858392": "lightotunnel35",
                          "0xd24b95551eb288ff82bb625dcd7f32f62abdef76": "FakePolls",
                          "0x23d81ba9371e576015c1e562db09c689f56b0288": "flawfence",
                          "0x76eca4109d0dfe8649d5e3861dfccac67ae7d630": "hqb.prediction",
                          "0xe234959595e01dacd391a9502a6ad0edf4e3304a": "0xa7517ed7",
                          "0x6139c42e48cf190e67a0a85d492413b499336b7a": "RememberAmalek",
                      }},
    # Weekly scout pool (polytrader/scout.py, state/scout.json): traders whose past 60-day copyable return on
    # real prices is above 30%. Traders with 30+ settled bets here at >= +3% are promoted into millionaires.
    "tryout": {"bench": False, "slice_filter": True, "start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout",
               "skip_in_game": True, "skip_if_other_side": True},
    # Dec 3, cheaper buying on Polymarket US (user picked ideas 1 and 2):
    # (1) *_limit: post a limit order at the trader's price instead of paying the taker fee + slippage
    #     (30-min expiry; filled only if the market later trades at or below it).
    # (2) *_usgate: buy only when Polymarket US's current ask is at or below the trader's price, at that ask.
    "millionaires_limit": {"start_cash": 10_000.0, "stake": 10.0, "mode": "maker", "skip_in_game": True,
                           "skip_if_other_side": True, "include_promoted": True, "wallets_from": "millionaires"},
    "millionaires_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True,
                            "skip_in_game": True, "skip_if_other_side": True, "include_promoted": True,
                            "wallets_from": "millionaires"},
    "tryout_limit": {"start_cash": 10_000.0, "stake": 10.0, "mode": "maker", "source": "scout",
                     "skip_in_game": True, "skip_if_other_side": True},
    "tryout_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout", "us_price_gate": True,
                      "skip_in_game": True, "skip_if_other_side": True},
    # Dec 3 (user chose "run both side by side"): closing-line scout. Candidates also come from scanning
    # Polymarket US markets for $200+ bettors; admitted if they beat the pre-game price by > 2c on average.
    # Walk-forward Sep 3 - Dec 1, US-only: +9.0% on 551 bets vs -4.6% for the >30% return rule on the same pool.
    "clv_tryout": {"bench": False, "slice_filter": True, "start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv",
                   "skip_in_game": True, "skip_if_other_side": True},
    "clv_tryout_limit": {"start_cash": 10_000.0, "stake": 10.0, "mode": "maker", "source": "scout_clv",
                         "skip_in_game": True, "skip_if_other_side": True},
    # Dec 4: real US prices with a small premium allowed (usgate books found US cheaper-or-equal on only
    # ~2-3% of signals). Measures whether paying +1c/+2c over the trader still pays.
    "millionaires_usgate1c": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True,
                              "us_price_tolerance": 0.01, "skip_in_game": True, "skip_if_other_side": True,
                              "include_promoted": True, "wallets_from": "millionaires"},
    "millionaires_usgate2c": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True,
                              "us_price_tolerance": 0.02, "skip_in_game": True, "skip_if_other_side": True,
                              "include_promoted": True, "wallets_from": "millionaires"},
    "clv_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv", "us_price_gate": True,
                   "skip_in_game": True, "skip_if_other_side": True},
    "clv_usgate2c": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv", "us_price_gate": True,
                     "us_price_tolerance": 0.02, "skip_in_game": True, "skip_if_other_side": True},
    # Dec 14: traders found by the wider US-market scout (scout.py --us), judged on real US prices.
    "us_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_us", "us_price_gate": True,
                  "skip_in_game": True, "skip_if_other_side": True},
    # Dec 15 (user chose "Add paper book"): top 10 trader x sport slices from the --us scout (state/scout_slices.json),
    # same live filters (US gate, taken trades, pre-game, 15-min skip). Research only; frozen rule, review after 8-12 weeks.
    "slices_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_slices", "us_price_gate": True,
                      "skip_in_game": True, "skip_if_other_side": True, "taker_only": True, "min_minutes_before": 15},
    "hrh_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True,
                   "wallets": {"0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"},
                   "pregame_only": True, "skip_if_other_side": True, "hot_7d_pnl": 210_000},
    "homerunhazard": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker",
                      "wallets": {"0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"}},
    # Dec 4 (user): follow proven election bettors on election bets only, judged on 2 years of US election
    # bets (python -m polytrader.scout --elections -> state/scout_elections.json).
    # Dec 6 (user asked for HRH-style indicators): across all copied traders since Nov 30, entries priced
    # 50-65c were about breakeven (-0.5% on 1,762 bets; positive in 3 of 4 time slices) while under-50c lost
    # -8% and 65c+ lost -12%. Same pools, only 50-65c entries.
    "millionaires_mid": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "skip_in_game": True,
                         "skip_if_other_side": True, "include_promoted": True, "wallets_from": "millionaires",
                         "min_price": 0.50, "max_price": 0.65},
    "clv_mid": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv",
                "skip_in_game": True, "skip_if_other_side": True, "min_price": 0.50, "max_price": 0.65},
    # Dec 7 (user): bets placed 12h+ before the game (traders reading line movement). From the 752k-bet US
    # catalogue (polymarket/catalogue): these traders' early bets returned +20% to +65% on 59-293 bets each.
    "early_birds": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "pregame_only": True, "min_hours_before": 12,
                    "skip_if_other_side": True, "us_price_gate": True, "us_price_tolerance": 0.02,
                    "wallets": {"0x970998da056e60c707d9b1fc55cfdf3d68c252ab": "Cypya",
                                "0xf64745161e46cbd2143f021edd92cf6bed850ccb": "qZ83rxV0x7Kqj9T",
                                "0xeecca68c6ba447d104fe8945aa143344dd858392": "lightotunnel35",
                                "0x3f2c106ce6f2b22c5db52feba19be7dabc45db9d": "syh3186",
                                "0xb7271c112cbd83eb4c1ef1b554ff963604ae2a9d": "Elaran1993",
                                "0xc0f89d4e30b3ab40ab1f1979ebdcf8a02c39ae2e": "lukibazdonauki754",
                                "0xecc1a819084d80c7e53191eb2a59c1f6c2589717": "cukkerman"}},
    # Dec 7 (user approved): per-trader rules from state/trader_rules.json (skip a trader's timing window or sport
    # with 20+ bets at ROI < -5% over 120 days; stake x clamp(ROI/5%, 0.5, 2)). Walk-forward test (learn on
    # days 120-60, test on last 60, 28.5k bets): baseline +5.2%, skip rules +4.7%, skip rules + sizing +6.8%.
    "millionaires_rules": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "skip_in_game": False,
                           "skip_if_other_side": True, "include_promoted": True, "wallets_from": "millionaires", "trader_rules": True},
    "tryout_rules": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout",
                     "skip_if_other_side": True, "trader_rules": True},
    "clv_rules": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv",
                  "skip_if_other_side": True, "trader_rules": True},
    "edge_sized_usgate": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True,
                          "skip_if_other_side": True, "trader_rules": True, "edge_sized": True, "sports_only": True,
                          "wallets_from_books": ["millionaires", "tryout", "clv_tryout", "homerunhazard", "early_birds"]},
    "elections": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_elections",
                  "only_elections": True, "skip_if_other_side": True},
    # Dec 10 (user: "put it in our research bucket under takentrades"): the live keep list's traders, but only fills
    # where the trader took the price themselves. data-api /v2/trades is taker-only by default, so every study saw
    # only those; the books copy /activity, which also has fills where someone hit the trader's resting order.
    # Live Nov 30-Dec 9: resting-order copies lost in every book (VeryLucky888 -8% on 1,007; HomeRunHazard -6.2% on
    # 2,879) while taken trades made money (HomeRunHazard +1.4% on 1,048; +19% on 68 in hrh_usgate).
    # Same US price gate and filters as the live books. Research only.
    "takentrades": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True, "taker_only": True, "sports_only": True,
                    "skip_in_game": True, "skip_if_other_side": True,
                    "wallets": {"0x6d3c5bd13984b2de47c3a88ddc455309aab3d294": "VeryLucky888",
                                "0xd38b71f3e8ed1af71983e5c309eac3dfa9b35029": "primm",
                                "0x52b7fc8a97df5f18974c06a83909f60c81010aa1": "SimpleTony",
                                "0xc0f89d4e30b3ab40ab1f1979ebdcf8a02c39ae2e": "lukibazdonauki754",
                                "0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"}},
    # Dec 14 (user: "keep it separate as a research book, but highlight it on the research page"): takentrades, but the
    # stake scales with how much the trader put on this outcome vs their usual size (polytrader/conviction.py).
    # Backtest, real US prices, Sep 26-Dec 9: flat +4.4% (1,949 bets, $861) vs sized 0.5-2x +6.9% (90% +1.5 to +12.7), $1,876.
    "conviction": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True, "taker_only": True,
                   "sports_only": True, "skip_in_game": True, "skip_if_other_side": True, "conviction_sized": True,
                   "wallets_from_books": ["takentrades"]},
    "clv_strong": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "source": "scout_clv", "us_price_gate": True,
                   "taker_only": True, "strong_slices_only": True, "skip_in_game": True, "skip_if_other_side": True},
}

# Dec 4 (user): sports pools are picked on sports bets only, so their books skip election bets
# (those traders' election skill is judged separately in the elections book).
for _b in BOOKS.values():
    if _b.get("source") in ("scout", "scout_clv", "scout_millionaires") or _b.get("wallets_from"):
        _b["sports_only"] = True

# Dec 9 keep list (user review "what would you keep if we went live today?"). Only these would run with real
# money; every other book keeps running as research and shows as "out of consideration" on the dashboard.
# Evidence is live paper results since Nov 30 (US-only since Dec 3) plus the walk-forward studies.
PAST_LIVE_BOOKS = {   # real money until Dec 23, now paper
    "millionaires_usgate": "+5.8% on 871 closed bets; matches the +5% out-of-sample study. Mostly VeryLucky888.",
    "us_usgate": "New Dec 14: traders from the wider US-market scout, picked on real US copy return (50+ copies, > 10%).",
    "clv_usgate": "Small live sample, but the CLV > 2c pick rule has the best walk-forward result (+9% on 551 bets).",
}
# Dec 10 (user approved): the live books copy only trades the trader took themselves, skipping fills where someone hit
# their resting order (takentrades research; real-US-price rerun: all fills -2.5%, taken trades only +4.2%).
for _b in PAST_LIVE_BOOKS:
    BOOKS[_b]["taker_only"] = True
    BOOKS[_b]["live_only"] = True
    BOOKS[_b]["min_minutes_before"] = 15  # Dec 14: skip bets placed in the last 15 min before the game
    # Dec 15 (user: "if users we follow have high ROI in politics, still take their positions"): followed traders'
    # election bets made +5.2% at their own price (642 bets, trader_scope.py); in-game bets lost (-7.1%) and stay out.
    BOOKS[_b]["allow_elections"] = True
# Dec 15 (user: "keep it flat and add conviction sizing to the test"): the live books' traders and rules, stake $5-20 by
# the trader's bet vs their 30-day median. Backtest on the top 12: flat +4.2% vs conviction +2.7%. Research only.
BOOKS["conviction_live"] = {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "us_price_gate": True, "taker_only": True,
                            "sports_only": True, "skip_in_game": True, "min_minutes_before": 15, "conviction_sized": True,
                            "wallets_from_books": list(PAST_LIVE_BOOKS)}
# Dec 22 (paper): live traders, only in sports where they are also a top-10 slice; $10 scaled by their dollars, up to 5x.
# Sizes are close to the backtest, not equal: 30-day plain average here, 60-day weighted by bets there. The fill note keeps the multiplier, so flat stakes can be scored from the same bets. Backtest: ideas.csv agree_dollars.
BOOKS["agree_dollars"] = {**BOOKS["slices_usgate"], "live_only": True, "dollar_sized": True, "one_per_game": True}
# Dec 23 (user asked to track both): the 5 best trader + sport pairs over 120 days, the top 5 per sport skipping sports
# where nobody scores 10%+, and both together. One bet a game, so the combined book never bets a duplicate (scout.py --pairs).
# Backtest on the wide pool: +5.0%, +3.5%, combined +4.7% (ideas.csv wide_pool_rules, sport_gate, both_rules).
SLICE_SOURCES = ("scout_slices", "scout_pairs", "scout_sports", "scout_both", "scout_close")
# close (Dec 24, user chose it): the 5 pairs that beat the closing price by most. Paper only (ideas.csv clv_vs_profit_picks).
for _s in ("pairs", "sports", "both", "close"):   # max_under: the backtest dropped asks 5c+ under the trader's price
    BOOKS[f"{_s}_usgate"] = {**BOOKS["slices_usgate"], "source": f"scout_{_s}", "pregame_only": True, "sports_only": True,
                             "one_per_game": True, "max_under": 0.05 + 1e-9}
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
# Dec 25: the weekly re-pick strategy (backtest/blank_page.py, picks in state/repick.json). $10 a bet, one bet a game, held to the end.
# Its own switch and its own loss limit: NEW_REAL_BUYS above only controls the old copy bets, REPICK_REAL only this strategy.
# False = dry run into the `repick_dry` book. Turning it on needs Josh's OK.
REPICK_REAL = False
# stop_usd: the most it can lose in total, open bets included. Once no $10 bet fits, it stays off until "restart" is raised by 1 (Josh's OK).
REPICK = {"stake": 10, "stop_usd": 200, "restart": 0}
# Not in BOOKS: it runs in its own loop (polytrader/repick.py) because the edge is gone 5 minutes after the trade (ideas.csv repick_live_timing).
REPICK_BOOK = {"start_cash": 10_000.0, "stake": 10.0, "source": "repick", "mode": "taker", "pregame_only": True,
               "min_minutes_before": 1, "one_per_game": True, "hold": True, "max_age_s": 120}
# Dec 14 (user): HomeRunHazard out of the live set (75-day real-US backtest -0.5% on 1,429 copies, live since Dec 10
# -11.4% on 33). hrh_usgate keeps running as research under the same rules.
BOOKS["hrh_usgate"]["taker_only"] = True
# What "the current strategy" means on the dashboard: the live books under today's rules, compared with the backtest
# that justified them (RESEARCH_LOG Dec 10, takentrades on real US prices, conflict rule on).
CURRENT_STRATEGY = {
    "since_utc": "2026-12-23 19:30",   # the 120-day pairs went live
    "rules": "Top 5 trader + sport pairs on a 120-day record, trades they took themselves, one bet a game",
    "backtest": {"roi": 0.050, "lo": -0.012, "hi": 0.114, "ci": "90%", "bets": 717, "pnl": 535,
                 "span": "Dec 2025 to Dec 2026 (53 weeks)", "how": "real Polymarket US prices, $15 bets"},
}
# Dec 14: the research page's spotlight card compares this book with its flat-stake twin.
SPOTLIGHT = {"book": "conviction", "vs": "takentrades", "since_utc": "2026-12-14 09:00",
             "title": "Conviction sizing", "rules": "Taken trades of the kept traders; stake $5-20 by the trader's bet size vs their usual",
             "backtest": {"roi": 0.069, "lo": 0.015, "hi": 0.127, "ci": "90%", "bets": 1949, "pnl": 1876, "flat_roi": 0.044, "flat_pnl": 861,
                          "span": "Sep 26 to Dec 9 (75 days)", "how": "real Polymarket US prices, $10 base stake"}}
# Dec 14 (user: "automatically take trader performance into account"): the live set is no longer a fixed list.
# A trader is live while their latest weekly scout score (last 60 days of taken trades, copied on real Polymarket US
# asks with the live price gate, after the API fee) has AUTO_LIVE["min_copies"]+ copies and return above AUTO_LIVE["min_ret"].
# The live books copy only these traders (live_only). Rule test (research/us_wf, 1,163-wallet US pool, real US asks,
# weekly walk-forward Oct 5-Nov 30): everyone -1.0%; 30+/4% -1.9%; 50+/10% +1.5% [90%: -1.8, +4.7], 5/8 green weeks.
# Past US copy return predicts only weakly, so the bar is set high.
# Dec 15 (user approved "set the cap at 12"): follow only the top 12 passing traders by that return. Backtest suite
# (backtest/, PR 19): all who pass (~21/wk) +1.7% per bet, top 3 -12%, top 5 +0.5%, top 10-12 +4.2 to +4.7%, 7/8 green.
# Dec 15 (user chose "Switch to top 5 (shrunk)"): 13-month walk-forward (backtest/, 52 weekly re-picks, Dec 2025-Dec 2026):
# top 12 by return +1.1%; top 5 by shrunk return (ret x copies / (copies + 100)) +5.2% [90%: +0.4, +9.9], 32/52 green weeks.
AUTO_LIVE = {"min_copies": 50, "min_ret": 0.10, "top": 5, "shrink": 100, "sources": ("scout_millionaires.json", "scout_clv.json", "scout.json", "scout_us.json")}


def _auto_live():
    import json
    out, shrunk = {}, {}
    for f in AUTO_LIVE["sources"]:
        try:
            pool = json.load(open(os.path.join(STATE, f))).get("pool", {})
        except (OSError, ValueError):
            continue
        for w, v in pool.items():
            if v.get("copies", 0) >= AUTO_LIVE["min_copies"] and (v.get("ret") or 0) > AUTO_LIVE["min_ret"]:
                out[v["name"]] = max(out.get(v["name"], 0), v["ret"])
                sh = v["ret"] * v["copies"] / (v["copies"] + AUTO_LIVE["shrink"])  # few copies count for less
                shrunk[v["name"]] = max(shrunk.get(v["name"], -9), sh)
    top = sorted(out, key=lambda n: -shrunk[n])[:AUTO_LIVE["top"]]
    return {n: out[n] for n in top}


TOP5_TRADERS = set(_auto_live())   # the old live rule: still picks for the past live books and agree_dollars, on paper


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
_PAYS_UP = "Pays above the trader's price; every such book loses."
_CLOSE = "Paper (Dec 24): the 5 trader + sport pairs that beat the closing price by most. Backtest: +1.5% a bet if the close is right, -2.7% in real results."
_LIMIT = "Limit fills are judged on the international tape, not Polymarket US: unconfirmed."
OUT_REASONS = {
    "close_usgate": _CLOSE,
    **{b: "Real money until Dec 23: the top 5 traders on a 60-day record. Backtest +2.4%, last six months -0.4%." for b in PAST_LIVE_BOOKS},
    "conviction_live": "Research (Dec 15): the old live traders with conviction sizing ($5-20). Backtest on the top 12: +2.7% vs flat +4.2%.",
    "hrh_usgate": "Removed from live Dec 14: HomeRunHazard copies -0.5% on 1,429 backtest bets after API fees. Kept running as research.",
    "millionaires": _PAYS_UP, "millionaires_usgate1c": _PAYS_UP, "millionaires_usgate2c": _PAYS_UP,
    "clv_usgate2c": _PAYS_UP, "millionaires_mid": _PAYS_UP, "clv_mid": _PAYS_UP + " Too few bets.",
    "consistent": _PAYS_UP + " Watchlist rule lost in the walk-forward.", "clv_tryout": _PAYS_UP,
    "consistent_limit": _LIMIT + " Profit is mostly from before the US-only switch.", "millionaires_limit": _LIMIT,
    "tryout_limit": _LIMIT, "clv_tryout_limit": _LIMIT, "nonsports_limit": _LIMIT + " Negative.",
    "millionaires_rules": "Per-trader rules failed live (-15%).", "tryout_rules": "Too few bets; >30% return scout failed.",
    "clv_rules": "Too few bets to judge.", "edge_sized_usgate": "Edge sizing did not help live (-1%).",
    "tryout": "The >30% past-return scout fails live and in the walk-forward.", "tryout_usgate": "The >30% past-return scout fails live.",
    "homerunhazard": "Negative at market prices.", "hrh_filtered": "Negative at market prices.",
    "hrh_filtered_scaled": "Negative at market prices.", "monthly_picks": "Negative live.",
    "early_birds": "Too new: no settled bets yet.",
    "clv_strong": "Research (Dec 10): CLV pool plus 13 pinned scan traders, only each trader's strong markets (CLV > 2c on 20+).",
    "conviction": "Research (Dec 14): takentrades with the stake scaled 0.5-2x by the trader's bet size vs their usual. Too new to judge.",
    "agree_dollars": "Research (Dec 22): the old live traders in their proven sports only, stake follows their dollars (5x cap). Paper only.",
    "slices_usgate": "Research (Dec 15): top 10 trader x sport slices on US copy return. Backtest +7.3%; paper only.",
    "takentrades": "Research (Dec 10): copies only trades the kept traders took themselves. Too new to judge.", "elections": "Too new: no settled bets yet.",
}

# Dec 7 (user): dropped from every book (catalogue: -34% over 95 bets, losing in every timing window).
DROPPED_WALLETS = {"0xe47c09fc713a466b73f8776c26008c4fe38ce31a"}  # bigbigrocket1
