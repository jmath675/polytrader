"""Copy to backtest/ideas/<id>.py. Don't change it once merged: a changed rule is a new idea with a new file and date."""
WHAT = "One plain sentence: whose bets, which bets, at what price"
WRITTEN = "2026-12-28"   # today: only bets placed after this day count


def bets(d):
    """Rows of d to copy. A bet may only use rows whose game ended before it: ts + hours_before * 3600 + 4 hours < the bet's ts, and known <= ts."""
    return d[(d.known <= d.ts) & (d.title == "nba ml")]
