"""Registry of the ideas tested before the nightly queue. New ideas go in backtest/queue/; results live in ideas.csv.

Runnable ideas have `select` (who to copy each week) and optionally `bet` (which of their bets to copy) and `delay`.
Unless an idea says otherwise it uses the live bet filter (skip the last 15 min before the game), so ideas are
compared on equal terms. Record-only ideas can't be replayed on this data; `prior` keeps their original result.
"""
from .engine import bar, min_minutes_before, price_band, last_k_pause, both

SKIP15 = min_minutes_before(15)
LIVE = bar(50, 0.10)    # PR 18 (Dec 14): 50+ gated US copies in 60 days, > 10% return (Dec 15: live = top 5 by shrunk return)


def idea(id, date, what, status, source, prior="", select=None, bet=SKIP15, delay=30, look=60, by="trader"):
    return dict(id=id, date=date, what=what, status=status, source=source, prior=prior,
                select=select, bet=bet, delay=delay, look=look, by=by)


IDEAS = [
    # --- who to copy -------------------------------------------------------------------------------------------
    idea("live_50_10", "2026-12-14", "LIVE: 50+ copies in 60d, return > 10%", "live", "PR 18, research/us_wf",
         "+1.5% [-1.8, +4.7], 5/8 green (no 15-min skip)", LIVE),
    idea("everyone", "2026-12-14", "Copy every trader in the US pool", "baseline", "research/us_wf",
         "-1.0%", bar()),
    idea("bar_30_4", "2026-12-14", "30+ copies, return > 4% (auto-keep card)", "rejected", "research/auto_keep, us_wf",
         "-1.9%", bar(30, 0.04)),
    idea("bar_50_4", "2026-12-14", "50+ copies, return > 4%", "rejected", "research/us_wf", "-0.6%", bar(50, 0.04)),
    idea("bar_50_0", "2026-12-14", "50+ copies, return > 0%", "rejected", "research/us_wf", "-1.4%", bar(50, 0.0)),
    idea("bar_30_10", "2026-12-14", "30+ copies, return > 10%", "rejected", "research/us_wf", "0.0%", bar(30, 0.10)),
    idea("bar_50_20", "2026-12-15", "50+ copies, return > 20% (stricter live bar)", "research", "this suite", "",
         bar(50, 0.20)),
    idea("ret_30", "2026-12-02", "Old scout: return > 30% (10+ copies)", "retired", "RESEARCH_LOG item 13",
         "+16.6% intl; -4.6% in wide US pool", bar(10, 0.30)),
    idea("clv_2c", "2026-12-03", "CLV scout: avg CLV > 2c on 10+ copies", "live (clv_usgate pool)", "RESEARCH_LOG item 16",
         "+9.0% intl walk-forward; -2.3% on US prices", bar(10, clv=2)),
    idea("bar_30_4_clv0", "2026-12-14", "30+ copies, > 4%, CLV >= 0", "rejected", "research/us_wf", "+0.8%",
         bar(30, 0.04, clv=-1e-9)),
    idea("millionaires_like", "2026-12-04", "Millionaires scout minus the $250k all-time filter: 30+, > 3%, CLV >= 0",
         "live (millionaires_usgate pool)", "RESEARCH_LOG item 17", "not walk-forward tested", bar(30, 0.03, clv=-1e-9)),
    idea("net_clv_1c", "2026-12-14", "Net CLV (CLV - fee - delay) > 1c and return > 0 (10+ copies)", "not built",
         "research/min_edge", "+5.1% [-1.0, +11.9] intl", bar(10, 0.0, net_clv=1)),
    idea("live_look30", "2026-12-14", "Live bar on a 30-day lookback", "research", "research/us_wf",
         "30/4 on 30d: -0.3%", LIVE, look=30),
    idea("live_look90", "2026-12-14", "Live bar on a 90-day lookback", "research", "research/us_wf",
         "30/4 on 90d: -1.6%", LIVE, look=90),
    idea("slices_top10", "2026-12-15", "Trader x sport slices: 30+ copies in that sport, > 10%, top 10 by shrunk return",
         "research", "this suite (hot-market test)", "", bar(30, 0.10, top=10, rank="shrunk"), by=["trader", "sport"]),
    idea("slices_top5", "2026-12-15", "Trader x sport slices, top 5 by shrunk return", "research", "this suite", "",
         bar(30, 0.10, top=5, rank="shrunk"), by=["trader", "sport"]),
    # --- which bets ---------------------------------------------------------------------------------------------
    idea("live_no_skip15", "2026-12-14", "Live traders, without the 15-min pre-game skip", "rejected", "research/us_wf bet_filters",
         "last 15 min -4.6% vs -1.1%", LIVE, bet=None),
    idea("live_skip60", "2026-12-15", "Live traders, skip the last 60 min before the game", "research", "this suite", "",
         LIVE, bet=min_minutes_before(60)),
    idea("live_50_65c", "2026-12-08", "Live traders, only 50-65c entries", "research book", "config.py 50-65c books",
         "50-65c -0.5% vs <50c -8%, 65c+ -12% (intl)", LIVE, bet=both(SKIP15, price_band(0.50, 0.65))),
    idea("live_pause50_0", "2026-12-04", "Live + pause a trader while last 50 copies < 0%", "shadow-logged", "PAUSE_RULES.md",
         "+6.83% vs +4.95% never-pause (180d, look-ahead pool)", LIVE, bet=both(SKIP15, last_k_pause(50, 0.0))),
    idea("live_pause50_m5", "2026-12-04", "Live + pause while last 50 copies < -5%", "shadow-logged", "PAUSE_RULES.md",
         "+6.36%", LIVE, bet=both(SKIP15, last_k_pause(50, -0.05))),
    idea("live_delay60", "2026-12-14", "Live, copying 60s after the trader instead of 30s", "check", "research/us_wf delay.py",
         "no difference at 1s vs 30-120s", LIVE, delay=60),
    # --- record-only: can't be replayed on this dataset ----------------------------------------------------------
    idea("taker_only", "2026-12-10", "Copy only trades the trader took (not resting-order fills)", "live", "RESEARCH_LOG Dec 10",
         "taken +4.2% vs all fills -2.5% (75d, real US prices); built into this dataset"),
    idea("conflict_rule", "2026-12-10", "Never hold both sides; follow the better trader in that sport/market", "live",
         "STRATEGY_SUMMARY 4", "fired once live; no measurable effect yet"),
    idea("us_gate_tolerance", "2026-12-04", "Buy when US ask <= trader price + 1c/2c", "rejected", "audits/rule_audit",
         "extra bets lost -12% to -15%"),
    idea("limit_orders", "2026-12-03", "Limit order at the trader's price (maker, no fee)", "research books",
         "RESEARCH_LOG item 14", "rarely fill (2 of 21 for HRH); fills judged on intl tape"),
    idea("conviction_sizing", "2026-12-14", "Stake 0.5-2x by trader's bet size vs usual", "research book (PR 16)",
         "STRATEGY_SUMMARY 8", "+6.9% vs flat +4.4%"),
    idea("kelly_sizing", "2026-12-14", "Kelly stake from trailing record", "rejected", "research/best_practices",
         "-1 to -2%, drawdown 60%+"),
    idea("drawdown_stop", "2026-12-14", "Stop after a drawdown", "rejected", "research/best_practices", "costs profit"),
    idea("per_game_cap", "2026-12-14", "Cap bets per game", "rejected", "research/best_practices",
         "later bets in a game are no worse"),
    idea("due_hot_hand", "2026-12-04", "Bet 1.5-2x after losing (or winning) weeks", "rejected", "PAUSE_RULES.md",
         "no due or hot-hand effect"),
    idea("clv_bench", "2026-12-04", "Bench trader while last 15 CLV < 0", "rejected", "PAUSE_RULES.md", "+3.54% vs +4.95%"),
    idea("losing_market_cut", "2026-12-10", "Cut trader x market after 50+ bets at < -10%", "not built",
         "RESEARCH_LOG Dec 10", "+0.2 pts per bet"),
    idea("slice_filter", "2026-12-04", "Skip trader x sport slices with CLV <= 0", "live (scout books)",
         "RESEARCH_LOG item 18", "+2.2% vs -0.6% intl; on US prices no better than whole traders"),
    idea("consensus_sizing", "2026-12-03", "Size up when several traders agree", "rejected", "RESEARCH_LOG item 14", "no gain"),
    idea("hrh_hot_week", "2026-11-30", "Pause HomeRunHazard after his best weeks", "research (hrh_usgate)",
         "RESEARCH_LOG item 7", "next fills -5.3% after top-20% weeks"),
    idea("fast_copy", "2026-12-04", "Websocket copy in ~1s instead of 30s", "live", "RESEARCH_LOG item 18",
         "+0.5 to +1.2 pts intl; no difference on US prices"),
    idea("first_mover", "2026-12-14", "Copy only first movers (no price rise in the 5 min before)", "rejected",
         "research/roi_ideas", "+2.2% (1,073) vs chasers +7.2% (876)"),
    idea("price_cushion", "2026-12-14", "Buy only when ask <= trader price minus 0.5-2c", "rejected", "research/roi_ideas",
         "ROI +11 to +14% but profit -$110 to -$522"),
    idea("sell_at_kickoff", "2026-12-14", "Sell the copy at kickoff instead of holding", "rejected", "research/roi_ideas",
         "-5.5%, -$1,935 [-2,965, -979]"),
    idea("trader_profiles", "2026-12-14", "Filter by trader profile (sectors, streak, form)", "rejected (vetted pools)",
         "tools/profiles.py", "no gain on vetted pools; helps only a weak wide pool"),
    idea("own_size", "2026-12-15", "Copy top 5 at their own bet size", "rejected", "research/own_size",
         "+8.1% [-4.3, +19.5] uncapped, max DD $6,073; not bankroll-safe"),
    idea("conviction_cap", "2026-12-15", "Conviction sizing with a cap above 2x (3x-5x, none)", "rejected",
         "research/cap_test", "ROI flat ~+2.7%, drawdown up (no cap DD $1,672)"),
    idea("steam_follow", "2026-12-15", "Follow sharp 3c+ line moves on intl Polymarket", "rejected", "research/steam",
         "-6.6% a bet (157), CLV -0.9c"),
    idea("nfl_trends", "2026-12-15", "31 podcast-style NFL betting trends", "research", "models/nfl/tests/nfl_trends.py",
         "0 of 31 significant out of sample; wind 15+ mph unders 57.5% (179)"),
    idea("nfl_model_trust", "2026-12-15", "Copy only when the NFL model agrees with the trader", "rejected",
         "models/nfl/tests/trust_nfl.py", "agree +1.4% vs disagree +5.4% (4,919 picks)"),
    idea("time_cap_48h", "2026-12-15", "Skip bets placed 48h+ before the game", "rejected", "timing/REPORT.md",
         "loss was postponed games; without them 2d+ +2.4% vs +0.4%"),
    idea("slices_mtype", "2026-12-16", "Trader x market-type slices (ml/spread/total)", "rejected", "backtest/slices.py",
         "top 10 +1.6%, second half -5.6%; sport slices do better"),
    idea("top5_strong_sports", "2026-12-16", "Top 5 traders, only their strong sports", "rejected", "backtest/slices.py",
         "+7.7% all, second half -2.1%"),
    idea("agreement_bets", "2026-12-16", "Bet more when another tracked trader is on the same side", "research",
         "backtest/slices.py", "+20.8% agreed vs +3.1% solo (250); -2.0% without the 10 best bets"),
]


def follow_count_ideas(ns=(3, 5, 8, 10, 12, 15, 20)):
    """How many traders to follow: the live bar, then only the top N by a trailing 60d stat (all = everyone passing)."""
    names = {"ret": "60d return", "shrunk": "shrunk 60d return", "n": "most copies"}
    out = [idea("live_top_all", "2026-12-15", "Live bar, follow everyone who passes", "follow-count", "this suite", "", LIVE)]
    for rank, name in names.items():
        out += [idea(f"live_top{n}_{rank}", "2026-12-15", f"Live bar, top {n} by {name}", "follow-count", "this suite", "",
                     bar(50, 0.10, top=n, rank=rank)) for n in ns]
    return out
