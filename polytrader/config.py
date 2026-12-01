"""All tunable settings in one place."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state")
REPORTS = os.path.join(ROOT, "reports")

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
    # out of sample in Oct-Nov (+7.4%/copy after 1c and fees). Dec 1 study, big_analysis.py.
    "millionaires": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker", "skip_in_game": True,
                     "skip_if_other_side": True,
                     "wallets": {
                         "0xd38b71f3e8ed1af71983e5c309eac3dfa9b35029": "primm",
                         "0xcc500cbcc8b7cf5bd21975ebbea34f21b5644c82": "justdance",
                         "0x924379a79c64b77ad5816ad362122a5f6228658e": "Kch-Temp",
                         "0xa19cbababc312f9df185e49d7004c249ed1ade6b": "Tokor",
                         "0xf705fa045201391d9632b7f3cde06a5e24453ca7": "0xf705fa04",
                         "0x7c3db723f1d4d8cb9c550095203b686cb11e5c6b": "Car",
                         "0x629bc4a1e53e1d475beb7ea3d388791e96dd995a": "lava-lava",
                         "0x44c1dfe43260c94ed4f1d00de2e1f80fb113ebc1": "aenews2",
                         "0x7c1ee865a785de4c00ee90ed86a38489fb8bbab3": "CandleHammerDrums",
                         "0x751a2b86cab503496efd325c8344e10159349ea1": "Sharky6999",
                         "0xf0318c32136c2db7fec88b84869aee6a1106c80c": "BreakTheBank",
                     }},
    "homerunhazard": {"start_cash": 10_000.0, "stake": 10.0, "mode": "taker",
                      "wallets": {"0x5268527977f700f9bf9b6d5cd843859e4e70135d": "HomeRunHazard"}},
}

# --- Digest email (GitHub secrets) ---
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
SMTP_USER = os.environ.get("GMAIL_USER", "")
SMTP_PASS = os.environ.get("GMAIL_APP_PASSWORD", "")
DIGEST_TO = os.environ.get("DIGEST_TO", "")
