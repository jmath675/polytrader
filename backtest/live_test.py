"""python -m backtest.live_test: score the ideas in backtest/ideas/ on bets placed after each was written, into ideas.csv (Tuesdays, by
backtest-history.yml). python -m backtest.live_test --old <id> tries one on the old bets, for coming up with ideas only: never a pass.

At most 3 ideas at once. Each is judged by the closing price, one bet a game, twice only: at 100 bets a clear loser is dropped, and at 300
it passes if its 90% range is above zero. Until then only the bet count is written, so nobody can stop at a lucky moment."""
import csv
import glob
import os
import runpy
import sys
import pandas as pd
from .engine import copy_roi, known_since, read_copies

HERE = os.path.dirname(os.path.abspath(__file__))
IDEAS, OUT, DATA = os.path.join(HERE, "ideas"), os.path.join(os.path.dirname(HERE), "ideas.csv"), os.path.join(HERE, "us_copies_wide.csv.gz")
SEEN, MAX_IDEAS, EARLY, FINAL = int(pd.Timestamp("2026-12-22").timestamp()), 3, 100, 300   # bets before SEEN (UTC) were used by hundreds of old tests

WEEK, RESULT = 7 * 86400, ["payout", "clv_c", "close"]


def load():
    d = read_copies(DATA)
    d["known"] = known_since(d)
    d["close"] = d.us_ask30 + d.clv_c / 100
    # a real book is 0-5c wide and within 5c of the bettor's price; anything else is an empty or mismatched one, which we'd see and skip
    mid, wide = (d.us_ask30 + 1 - d.us_opp30) / 2, d.us_ask30 + d.us_opp30 - 1
    d = d[wide.between(-1e-9, .05 + 1e-9) & ((mid - d.price).abs() <= .05 + 1e-9)]
    return d[d.payout.isin([0, 1])].sort_values("ts").reset_index(drop=True)


def score(b):
    """(average return if the closing price is right, low, high), 90% range."""
    r = copy_roi(b.px, b.close)
    half = 1.645 * r.std() / len(r) ** .5
    return r.mean(), r.mean() - half, r.mean() + half


def judge(b, before=("", "", "waiting")):
    """(check at 100, check at 300, verdict) from an idea's bets in time order. Late data can add older bets, so what was written before stays."""
    if before[2] in ("passed", "failed"): return before
    show = lambda s: f"{s[0]:+.1%} [{s[1]:+.1%}, {s[2]:+.1%}]"
    if len(b) < EARLY: return "", "", "waiting"
    a, first = score(b[:EARLY]), before[0]
    if not first and a[2] < 0: return show(a), "", "failed"
    first = first or show(a)
    if len(b) < FINAL: return first, "", "waiting"
    z = score(b[:FINAL])
    return first, show(z), "passed" if z[1] > 0 else "failed"


def bets(idea, d, start, end=float("inf")):
    """The idea's bets from start to end, first one per game. Week by week it sees only finished games, and the week's bets without results.
    px = the price we'd pay, 5 minutes after the bettor unless the idea sets it; more than 5c off theirs, or under 7 min to the game = no bet."""
    d = d[d.ts < end]
    settled, out = d.ts + d.hours_before * 3600 + 4 * 3600, []
    for w in sorted((d.ts[d.ts >= start] // WEEK).unique()):
        t = max(w * WEEK, start)
        now = d[(d.ts >= t) & (d.ts < (w + 1) * WEEK) & (d.known <= d.ts) & (d.hours_before > 7 / 60)]
        out.append(idea["bets"](d[(settled < t) & (d.known <= t)].copy(), now.drop(columns=RESULT)))
    if not out: return d.iloc[:0].assign(px=[])
    b = pd.concat(out)
    b = b.assign(px=b.px if "px" in b else b.us_5m, **{c: d[c].reindex(b.index) for c in RESULT})
    return b[b.px.between(.01, .99) & ((b.px - b.price).abs() <= .05 + 1e-9) & b.close.notna()].sort_values("ts").drop_duplicates("event")


def main(folder=IDEAS, out=OUT, load=load):
    files = [f for f in sorted(glob.glob(os.path.join(folder, "*.py"))) if not os.path.basename(f).startswith("_")]
    assert len(files) <= MAX_IDEAS, f"{len(files)} ideas, the limit is {MAX_IDEAS}: remove one first"
    old = {r["idea"]: (r["check_100"], r["check_300"], r["verdict"]) for r in csv.DictReader(open(out))} if os.path.exists(out) else {}
    d, rows = load() if files else None, []
    for f in files:
        name = os.path.basename(f)[:-3]
        try:   # one broken idea must not stop the others
            idea = runpy.run_path(f)
            b = bets(idea, d, max(int(pd.Timestamp(idea["WRITTEN"]).timestamp()) + 86400, SEEN))   # from the day after it was written
            rows.append([name, idea["WHAT"], idea["WRITTEN"], len(b), *judge(b, old.get(name, ("", "", "waiting")))])
        except Exception as e:
            a, z, v = old.get(name, ("", "", ""))
            rows.append([name, "", "", 0, a, z, v if v in ("passed", "failed") else f"error: {type(e).__name__}: {e}"[:200]])
        print(rows[-1])
    with open(out, "w", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerows([["idea", "what", "written", "new_bets", "check_100", "check_300", "verdict"], *rows])
    print(len(files), "ideas scored")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--old"]:
        d = load(); b = bets(runpy.run_path(os.path.join(IDEAS, sys.argv[2] + ".py")), d, int(d.ts.min()), SEEN)
        print(f"OLD BETS, not a test: {len(b)} bets, at close {score(b)[0]:+.1%} [{score(b)[1]:+.1%}, {score(b)[2]:+.1%}], real {copy_roi(b.px, b.payout).mean():+.1%}")
    else:
        main()
