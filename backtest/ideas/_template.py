"""Copy to backtest/ideas/<id>.py. Don't change it once merged: a changed rule is a new idea with a new file and date."""
WHAT = "One plain sentence: whose bets, which bets, at what price"
WRITTEN = "2026-12-28"   # today: only bets placed after this day count


def bets(past, now):
    """Called once a week. past = every finished bet so far, with results (payout, close, clv_c). now = this week's bets, without them.
    Return the rows of now to copy. Don't count later rows of now when deciding on an earlier one."""
    return now[now.title == "nba ml"]
