"""python -m backtest.chart : draw backtest/RESULTS.svg (ROI per idea with its 90% range) from results.csv. No extra deps."""
import os
import pandas as pd

HERE = os.path.dirname(__file__)
COLORS = {"live": "#1a7f37", "research": "#0969da"}   # everything else grey


def color(status):
    return next((c for k, c in COLORS.items() if str(status).startswith(k)), "#8c959f")


def svg(res):
    df = res.dropna(subset=["roi", "lo90", "hi90"]).sort_values("roi", ascending=False)
    lo, hi = min(df.lo90.min(), -1), max(df.hi90.max(), 1)
    left, w, row, top = 150, 470, 15, 34
    x = lambda v: left + (v - lo) / (hi - lo) * w
    h = top + row * len(df) + 24
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{left + w + 110}" height="{h}" font-family="sans-serif" font-size="10">',
           '<rect width="100%" height="100%" fill="white"/>',
           f'<text x="{left}" y="14" font-size="12" font-weight="bold">ROI per bet, 90% range (52 weekly re-picks)</text>',
           f'<text x="{left}" y="27" fill="#57606a">green = live, blue = research, grey = rejected/other</text>',
           f'<line x1="{x(0)}" y1="{top - 4}" x2="{x(0)}" y2="{h - 20}" stroke="#d0d7de"/>']
    for t in range(int(lo // 5 * 5), int(hi) + 1, 5):
        out.append(f'<text x="{x(t)}" y="{h - 6}" text-anchor="middle" fill="#57606a">{t:+d}%</text>')
    for i, r in enumerate(df.itertuples()):
        y, c = top + i * row + row / 2, color(r.status)
        out += [f'<text x="{left - 6}" y="{y + 3}" text-anchor="end">{r.id}</text>',
                f'<line x1="{x(r.lo90)}" y1="{y}" x2="{x(r.hi90)}" y2="{y}" stroke="{c}" stroke-width="2"/>',
                f'<circle cx="{x(r.roi)}" cy="{y}" r="3.5" fill="{c}"/>',
                f'<text x="{x(r.hi90) + 4}" y="{y + 3}" fill="#57606a">{r.roi:+.1f}% ({int(r.bets):,})</text>']
    return "\n".join(out + ["</svg>"])


def write(res=None):
    res = pd.read_csv(os.path.join(HERE, "results.csv")) if res is None else res
    open(os.path.join(HERE, "RESULTS.svg"), "w").write(svg(res))


if __name__ == "__main__":
    write()
