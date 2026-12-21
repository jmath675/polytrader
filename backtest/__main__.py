"""python -m backtest [--only id,id] : re-run every registered idea, write backtest/results.csv and RESULTS.svg."""
import argparse
import os
import pandas as pd
from .chart import write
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
    if args.only:
        print(r["id"], r.get("roi"), r.get("bets"))
res = pd.DataFrame(rows)
if not args.only:
    res.to_csv(os.path.join(HERE, "results.csv"), index=False)
    write(res)
    print(res.dropna(subset=["roi"]).nlargest(8, "roi")[["id", "bets", "roi", "lo90", "hi90"]].to_string(index=False))
