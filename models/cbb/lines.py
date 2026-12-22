"""Flatten ESPN odds into data/cbb/lines_<season>.csv.gz: open/close home spread, total and moneylines (first pre-game provider listed; in-game "Live Odds" skipped)."""
import gzip, json, sys, pandas as pd
def num(x):
    try: return float(str(x).replace("+", "")) if x not in (None, "", "EVEN") else (100.0 if x == "EVEN" else None)
    except ValueError: return None
def table(rows):
    out = []
    for r in rows:
        if not r["items"]: continue
        pre = [i for i in r["items"] if "live" not in str((i.get("provider") or {}).get("name", "")).lower()]  # live = in-game line
        if not pre: continue
        it = sorted(pre, key=lambda i: (i.get("provider") or {}).get("priority", 9))[0]
        h = it.get("homeTeamOdds") or {}; a = it.get("awayTeamOdds") or {}
        g = lambda side, when, k: num((((side.get(when) or {}).get(k) or {}).get("american")))
        tot = lambda when: num(((it.get(when) or {}).get("total") or {}).get("american"))
        out.append({"event_id": int(r["event_id"]), "provider": (it.get("provider") or {}).get("name"),
                    "open_spread": g(h, "open", "pointSpread"), "close_spread": g(h, "close", "pointSpread"),
                    "open_total": tot("open"), "close_total": tot("close"),
                    "close_home_ml": g(h, "close", "moneyLine"), "close_away_ml": g(a, "close", "moneyLine"),
                    "close_home_spread_odds": g(h, "close", "spread"), "close_away_spread_odds": g(a, "close", "spread")})
    return pd.DataFrame(out)
def flat(season):
    df = table(json.loads(l) for l in gzip.open(f"data/cbb/espn_odds_{season}.jsonl.gz", "rt")); df.to_csv(f"data/cbb/lines_{season}.csv.gz", index=False); return df
if __name__ == "__main__":
    for s in [int(x) for x in sys.argv[1:]] or [2023, 2024, 2025, 2026, 2027]:
        d = flat(s); print(s, len(d), d.close_spread.notna().sum(), "close spreads", d.close_total.notna().sum(), "close totals")
