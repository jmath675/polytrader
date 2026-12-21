"""python -m backtest [--only id,id] : re-run every registered idea, write backtest/results.csv and RESULTS.md."""
import argparse
import os
import pandas as pd
from . import engine as E
from .engine import load, walk_forward, summarize
from .ideas import IDEAS, follow_count_ideas

HERE = os.path.dirname(__file__)
ap = argparse.ArgumentParser()
ap.add_argument("--only", help="comma-separated idea ids")
args = ap.parse_args()

ideas = IDEAS + follow_count_ideas()
if args.only:
    ideas = [i for i in ideas if i["id"] in args.only.split(",")]
data, rows = {}, []
for i in ideas:
    r = {k: i[k] for k in ("id", "date", "what", "status", "source", "prior")}
    if i["select"] is not None:
        if i["delay"] not in data:
            data[i["delay"]] = load(i["delay"])
        r.update(summarize(walk_forward(data[i["delay"]], i["select"], i["bet"], look=i["look"], by=i["by"])))
    rows.append(r)
    print(r["id"], r.get("roi"), r.get("bets"))
res = pd.DataFrame(rows)
if not args.only:
    res.to_csv(os.path.join(HERE, "results.csv"), index=False)


def md(df, cols=("id", "what", "status", "traders_wk", "bets", "roi", "lo90", "hi90", "pnl10", "green", "prior")):
    cols = list(cols)
    df = df[cols].astype(object).where(df[cols].notna(), "")
    for c in ("bets", "pnl10"):
        if c in cols:
            df[c] = [int(v) if v != "" else "" for v in df[c]]
    return "\n".join(["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)] +
                     ["| " + " | ".join(str(v) for v in row) + " |" for row in df.values])


ran = res[res.bets.notna()] if "bets" in res else res.iloc[0:0]
e30 = data.get(30) if data else load()
wk = E.weeks_for(e30)
out = ["# Backtest suite results", "",
       f"Weekly walk-forward {wk[0]:%b %d, %Y}-{wk[-1] + pd.Timedelta(days=6):%b %d, %Y} ({len(wk)} re-picks), "
       f"{e30.trader.nunique():,}-wallet US pool, taken pre-game trades, real Polymarket US",
       "asks 30s after the trader (gate: ask <= trader price), US API taker fee 0.0695·p·(1-p), $10 a bet.",
       "Every idea skips the last 15 min before the game unless it says otherwise. roi = % per bet; lo90/hi90 = 90% range",
       "(weeks resampled); pnl10 = profit at $10 a bet; prior = the result when the idea was first tested.", "",
       "**Find a test:** search this page for a word (e.g. `conviction`, `slices`); the `source` column says where the",
       "full write-up lives. Add new ideas to `ideas.py`, never a new results file.", "",
       "![ROI per idea](RESULTS.svg)", "",
       "## Re-run ideas", "", md(ran[~ran.status.eq("follow-count")]), "",
       "## How many traders to follow", "", md(ran[ran.status.eq("follow-count")]), "",
       "## Record-only ideas (not replayable on this data)", "", md(res[res.get("bets", pd.Series(index=res.index)).isna()], ("id", "what", "status", "date", "source", "prior")), ""]
if not args.only:
    open(os.path.join(HERE, "RESULTS.md"), "w").write("\n".join(out))
    from .chart import write
    write(res)
