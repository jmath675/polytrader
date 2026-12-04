"""Spoken betting trends from podcast transcripts, found by pattern (free, instant): records like
"18-0-2 straight up", "2-13 against the spread", "covered one out of their last 11". Writes state/trends.md
(newest episode first), each with its timestamp and the surrounding sentence for context."""
import glob, re

N = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|o|oh|zero)"
STAT = re.compile(rf"\b{N}( and | in | of |-){N}\b.{{0,60}}(against the spread|straight up|\bats\b|covering|cover)|"
                  rf"(against the spread|straight up|\bats\b).{{0,40}}\b{N}( and | of |-){N}\b|"
                  rf"\bcovered {N} (of|out of) (their |his )?(last )?{N}", re.I)


def find(path):
    L = open(path).read().splitlines()
    rows = [(m.group(1), m.group(2)) for m in (re.match(r"^\[\s*(\d+:\d\d)\]\s*(.*)", l) for l in L[2:]) if m]
    out, used = [], set()
    for i in range(len(rows)):
        two = rows[i][1] + " " + (rows[i + 1][1] if i + 1 < len(rows) else "")
        if i in used or not STAT.search(two): continue
        lo, hi = max(0, i - 1), min(len(rows), i + 3)
        used.update(range(lo, hi))
        out.append((rows[i][0], " ".join(r[1] for r in rows[lo:hi])))
    return L[0].lstrip("# "), out


def main():
    md = ["# Spoken betting trends (Sharp or Square)", ""]
    for p in sorted(glob.glob("state/podcasts/*.txt"), reverse=True):
        title, hits = find(p)
        if not hits: continue
        md += [f"## {p[-14:-4]} · {title}", ""] + [f"- `{t}` {s}" for t, s in hits] + [""]
    open("state/trends.md", "w").write("\n".join(md))
    print(sum(1 for l in md if l.startswith("- ")), "trends")


if __name__ == "__main__":
    main()
