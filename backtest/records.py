"""python -m backtest.records: who the bot may copy, into state/records.json (Tuesdays, by backtest-history.yml).
A bettor's record in a sport = cents the closing price beat the US price 5 minutes after their bets, over their finished bets of the last
90 days, shrunk by 30 zero bets. Same formula as backtest/ideas/."""
import json
import os
import time
import pandas as pd
from .live_test import HERE, load

OUT, MIN = os.path.join(os.path.dirname(HERE), "state", "records.json"), 0.5


def records(d, now):
    p = d[(d.ts + d.hours_before * 3600 + 4 * 3600 < now) & (d.ts >= now - 90 * 86400) & (d.known <= d.ts) & (d.hours_before > 7 / 60)
          & ((d.us_5m - d.price).abs() <= .05) & d.close.notna()]
    g = ((p.close - p.us_5m) * 100).groupby([p.trader, p.title.str.split().str[0]]).agg(["sum", "count"])
    return (g["sum"] / (g["count"] + 30)).rename_axis(["trader", "sport"])


if __name__ == "__main__":
    d = load()
    w = pd.read_csv(os.path.join(HERE, "copy_wallets.csv.gz")).drop_duplicates("trader", keep=False).set_index("trader").wallet
    r = records(d, time.time())
    r = r[(r > MIN) & r.index.get_level_values(0).isin(w.index)].sort_values(ascending=False)
    json.dump({"updated_ts": int(d.ts.max()), "slices": [{"wallet": w[t].lower(), "name": t, "sport": s, "record": round(x, 3)} for (t, s), x in r.items()]},
              open(OUT, "w"), indent=1)   # dated by its newest bet, so a refresh that adds nothing goes stale
    print(len(r), "bettor + sport records above", MIN)
