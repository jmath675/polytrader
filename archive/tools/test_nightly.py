"""python3 tools/test_nightly.py: nightly idea queue (verdicts, one data load, a broken rule doesn't stop the rest)."""
import csv, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pandas as pd
from backtest import nightly as N

r = lambda bets, lo, hi, roi=1.0: dict(bets=bets, lo90=lo, hi90=hi, roi=roi, fair=0.5)
assert N.verdict(r(299, 5, 9), r(150, 0, 0)) == "too few bets"
assert N.verdict(r(300, 0.1, 9), r(150, 0, 0)) == "promising"
assert N.verdict(r(300, 0.1, 9), r(150, 0, 0, roi=-1.0)) == "unclear"    # recent half lost
assert N.verdict(r(300, 0.1, 9), r(0, None, None, roi=None)) == "unclear"
assert N.verdict(r(300, -1, 9), r(150, 0, 0)) == "unclear"
assert N.verdict({**r(300, 0.1, 9), "fair": None}, r(150, 0, 0)) == "unclear"   # no closing prices
assert N.verdict({**r(300, 0.1, 9), "fair": -2.8}, r(150, 0, 0)) == "unclear"   # won, but did not beat the closing price
assert N.verdict(r(300, -9, -1), r(150, 0, 0)) == "rejected"

D, T0 = 86400, int(pd.Timestamp("2026-08-03", tz="UTC").timestamp())
rows = pd.DataFrame({"ts": [T0 + i * D // 8 for i in range(8 * 90)]})
rows = rows.assign(trader="a", price=0.5, ask=0.5, roi=0.9, fair=0.1, clv_c=0.0, hours_before=1.0, settled=rows.ts + 5 * 3600, known=0)
loads = []
def fake_load(delay):
    loads.append(delay)
    return rows

with tempfile.TemporaryDirectory() as q:
    os.mkdir(f"{q}/done")
    imp = "from backtest.ideas import idea\nfrom backtest.engine import bar\n"
    ok = imp + "IDEA = idea('{0}', '2026-12-21', 'what, {0}', 'queued', 's', select=bar({1}))\n"
    for name, src in {"a_good": ok.format("a_good", 0), "b_broken": "1/0\n", "c_good": ok.format("c_good", 0),
                      "d_none": ok.format("d_none", 10**6), "_template": "1/0\n"}.items():
        open(f"{q}/{name}.py", "w").write(src)
    ledger = f"{q}/ideas.csv"
    open(ledger, "w").write("idea,result,verdict,date\n")
    N.main(q, ledger, fake_load)
    got = list(csv.DictReader(open(ledger)))
    assert [g["verdict"] for g in got] == ["promising", "error", "promising", "too few bets"], got
    assert got[0]["idea"] == "a_good: what, a_good" and "ZeroDivisionError" in got[1]["result"]
    assert loads == [30]                                                  # data read once for all ideas
    assert sorted(os.listdir(f"{q}/done")) == ["a_good.py", "b_broken.py", "c_good.py", "d_none.py"]
    assert os.path.exists(f"{q}/_template.py")
print("ok")
