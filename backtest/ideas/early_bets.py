"""Prices a day or more out are softer."""
WHAT = "Bettors with a 0.5c+ record betting over 24 hours before the game, when the US price is 1c+ under theirs"
WRITTEN = "2026-12-28"


def bets(past, now):
    """Record = cents the close beat the 5-minute US price, last 90 days, same sport, shrunk by 30 zero bets. We buy at the first US price after the bet."""
    past, now = [x.assign(sport=x.title.str.split().str[0]) for x in (past, now)]
    p = past[(past.ts >= now.ts.min() // 604800 * 604800 - 90 * 86400) & (past.known <= past.ts) & (past.hours_before > 7 / 60)
             & ((past.us_5m - past.price).abs() <= .05) & past.close.notna()]
    g = ((p.close - p.us_5m) * 100).groupby([p.trader, p.sport]).agg(["sum", "count"])
    now = now.join((g["sum"] / (g["count"] + 30)).rename("record"), on=["trader", "sport"]).assign(px=now.us_ask30)
    return now[(now.record > .5) & (now.hours_before > 24) & (now.price - now.px >= .01 - 1e-9)]
