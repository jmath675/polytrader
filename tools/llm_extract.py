"""Free pick + trend extraction from a podcast transcript with a local open-source model (Ollama, on the
GitHub runner). Splits the transcript into ~10-minute chunks and asks the model for bets and betting trends
in each, as JSON. Usage: python tools/llm_extract.py <ollama-model> <YYYY-MM-DD>
Writes state/llm/<model-tag>/<date>.json with picks, trends and timing."""
import json, os, re, sys, time
import requests

MODEL, DATE = sys.argv[1], sys.argv[2]
SRC = f"state/podcasts/{DATE}.txt"
OUT = f"state/llm/{re.sub(r'[^a-z0-9.]+', '-', MODEL.lower())}/{DATE}.json"
PROMPT = """You read part of a transcript of "Sharp or Square", an NFL betting podcast (hosts Chad Millman and Simon Hunter).
Extract ONLY what is said in this part. Return JSON: {"picks": [...], "trends": [...]}.
picks: bets the hosts say they are making or recommending. Each: {"segment": one of "official_five", "brass_balls",
"sharp_vs_square", "chads_choice", "simon_says", "underdog_round_robin", "favorites_round_robin", "biggest_bet",
"discord_grouper", "other"; "team": NFL team name; "bet": "spread" | "moneyline" | "total" | "teaser" | "prop" | "other";
"line": number or null (spread from that team's side, e.g. -3.5 or 6.5); "who": "Chad" | "Simon" | "both" | null;
"quote": short exact words}.
trends: betting stats or trends cited (records against the spread, situational angles). Each: {"team": team or null,
"trend": the stat in plain words, "quote": short exact words}. Only include stats actually spoken in this part.
If nothing, return empty lists. Transcript part:
"""


# Only send the model the parts that matter: named-bet segments and spoken stats (much faster, fewer mix-ups).
CUE = re.compile(r"brass balls|chad'?s choice|simon says|round robin|sharp (versus|vs|v|or) square|final five|official|"
                 r"reiterate|biggest bets?|discord|against the spread|\bats\b|straight up|\b\d+ and \d+\b|"
                 r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)( and | of )(oh|zero|one|two|three|"
                 r"four|five|six|seven|eight|nine|ten|eleven|twelve)\b|since 20\d\d|covered|cover", re.I)


def chunks(lines, pad=6, size=70):
    keep = sorted({j for i, l in enumerate(lines) if CUE.search(l) for j in range(max(0, i - pad), min(len(lines), i + pad + 1))})
    part, start = [], None
    for j in keep:
        if part and (j != prev + 1 or len(part) >= size):
            yield start, part
            part = []
        if not part: start = j
        part.append(lines[j]); prev = j
    if part: yield start, part


def main():
    L = open(SRC).read().splitlines()
    title, body = L[0], L[2:]
    t0, out = time.time(), {"model": MODEL, "date": DATE, "title": title, "chunks": [], "picks": [], "trends": []}
    for i, part in chunks(body):
        text = "\n".join(re.sub(r"^\[\s*", "[", l) for l in part)
        t = time.time()
        req = {
            "model": MODEL, "prompt": PROMPT + text, "format": "json", "stream": False,
            "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 1200}}
        try:
            r = requests.post("http://localhost:11434/api/generate", timeout=900, json=req)
            d = json.loads(r.json().get("response") or "{}")
        except Exception:
            d = {}
        start = part[0][:8] if part else ""
        for k in ("picks", "trends"):
            for x in d.get(k) or []:
                if isinstance(x, dict):
                    out[k].append({**x, "at": start})
        out["chunks"].append({"line": i, "secs": round(time.time() - t, 1)})
        print(f"chunk {i}: {time.time() - t:.0f}s, {len(d.get('picks') or [])} picks, {len(d.get('trends') or [])} trends", flush=True)
    out["secs_total"] = round(time.time() - t0, 1)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(out, open(OUT, "w"), indent=1)
    print("wrote", OUT, out["secs_total"], "s")


if __name__ == "__main__":
    main()
