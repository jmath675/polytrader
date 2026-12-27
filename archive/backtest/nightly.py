"""python -m backtest.nightly: run every rule file in backtest/queue/ on one load of the data, add a row each to ideas.csv.

A rule file sets IDEA = idea(...), see backtest/queue/_template.py. Files move to queue/done/ once run, pass or fail.
"""
import csv
import datetime
import glob
import os
import runpy
from .engine import DATA, load, summarize, walk_forward

HERE = os.path.dirname(os.path.abspath(__file__))
QUEUE, LEDGER = os.path.join(HERE, "queue"), os.path.join(os.path.dirname(HERE), "ideas.csv")
WIDE, MAX_ENTRIES = os.environ.get("BT_DATA") or DATA.replace("us_copies", "us_copies_wide"), 6000   # the live scout's pool and its cap (scout.PAIR_MAX_ENTRIES)
MIN_BETS = 300   # fewer than this can't tell a 5% edge from luck


def load_wide(delay):
    """us_copies.csv.gz misses newer traders (ideas.csv backtest_trader_pool_bug), so rules are tested on the wide file."""
    e = load(delay, WIDE)
    return e[e.n120 <= MAX_ENTRIES].reset_index(drop=True)


def verdict(full, late):
    """promising = the 90% range is above zero, the most recent half also made money, and the bets beat the closing price by
    more than the fee (no closing prices = not promising). Not proof, only worth a closer look."""
    if full["bets"] < MIN_BETS:
        return "too few bets"
    if full["lo90"] > 0 and (late["roi"] or 0) > 0 and (full.get("fair") or 0) > 0:
        return "promising"
    return "rejected" if full["hi90"] < 0 else "unclear"


def test(i, data):
    parts = walk_forward(data, i["select"], i["bet"], look=i["look"], by=i["by"])
    full, late = summarize(parts), summarize(parts[len(parts) // 2:])
    if not full["bets"]:
        return "no bets matched", "too few bets"
    late_roi = "no bets" if late["roi"] is None else f"{late['roi']:+.1f}%"
    return (f"{full['roi']:+.1f}% [{full['lo90']:+.1f}, {full['hi90']:+.1f}] on {full['bets']} bets, "
            f"{full['green']} green weeks, recent half {late_roi}"
            + (f", {full['fair']:+.1f}% if the closing price is right" if full["fair"] is not None else "")), verdict(full, late)


def main(queue=QUEUE, ledger=LEDGER, load=load_wide):
    files = [f for f in sorted(glob.glob(os.path.join(queue, "*.py"))) if not os.path.basename(f).startswith("_")]
    data = {}
    for f in files:
        name = os.path.basename(f)[:-3]
        try:   # one broken rule must not stop the others
            i = runpy.run_path(f)["IDEA"]
            name = f"{i['id']}: {i['what']}"
            if i["delay"] not in data:
                data[i["delay"]] = load(i["delay"])
            result, v = test(i, data[i["delay"]])
            if os.environ.get("BT_DATA"): result += f" (data: {os.path.basename(WIDE)})"
        except Exception as e:
            result, v = f"{type(e).__name__}: {e}"[:200], "error"
        with open(ledger, "a", newline="") as out:
            csv.writer(out, lineterminator="\n").writerow([name, result, v, datetime.date.today().isoformat()])
        os.replace(f, os.path.join(queue, "done", os.path.basename(f)))
        print(f"{v:12} {name[:60]} | {result}")
    print(f"{len(files)} ideas run")


if __name__ == "__main__":
    main()
