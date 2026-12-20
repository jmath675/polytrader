"""Fine-grained sectors (Dec 20, user): sport x bet type x side, e.g. "nba under", "nfl spread fav", "cbb ml dog".

The dashboard's Sectors panel lists them with backtest and paper ROI; sectors switched off there are written to
state/sectors.json ({"off": [...]}) by the set-sectors workflow, and run.py skips new buys in those sectors.
"""
import json
import os
import re

ESPORTS = {"cs2", "lol", "val", "dota2", "codmw", "r6siege"}
TENNIS = {"atp", "wta"}
SOCCER = {"epl", "lal", "bun", "sea", "ucl", "uel", "uecl", "mls", "bel1", "ere", "spl", "cdr", "ecu1", "acle", "bra",
          "uzb1", "uwcl", "wsl", "fl1", "por", "tur", "mex", "arg", "efl", "elc", "unl", "fifa", "jap", "kor", "aus"}
NONSPORTS = {"Politics", "Elections", "Geopolitics", "Crypto", "Economy", "Finance", "Business", "Tech", "Science",
             "Weather", "Culture", "Pop Culture", "Mentions"}
PROP = re.compile(r"\b(points|rebounds|assists|threes|3-pointers|pts|reb|ast|yards|touchdowns?|receptions|strikeouts|"
                  r"hits|goals|saves|shots|sacks|kills)\b", re.I)


def sport_of(event_slug):
    pre = str(event_slug or "").split("-")[0].lower()
    return "esports" if pre in ESPORTS else "tennis" if pre in TENNIS else "soccer" if pre in SOCCER else pre or "other"


def bet_type(title, outcome="", price=None):
    """ml fav / ml dog / spread fav / spread dog / over / under / 1h / prop / draw. Unknown side -> 'total' / 'spread'."""
    t = str(title or "")
    head, _, tail = t.partition(":")
    if "draw" in t.lower():
        return "draw"
    if tail and " vs" not in head and not head.lower().startswith("spread") and PROP.search(tail):
        return "prop"  # "LeBron James: Points O/U 25.5"
    if re.search(r"\b[12]H\b|\b1st half\b|\b[1-4]Q\b", t):
        return "1h"
    if "O/U" in t or t.endswith(" total"):
        return {"over": "over", "under": "under"}.get(str(outcome).lower(), "total")
    if t.lower().startswith("spread") or t.endswith(" spread"):
        m = re.match(r"spread:\s*(.+?)\s*\(", t, re.I)
        if not m or not outcome:
            return "spread"
        return "spread fav" if m.group(1).strip().lower() == str(outcome).strip().lower() else "spread dog"
    if price is None or price == "":
        return "ml"
    return "ml fav" if float(price) >= 0.5 else "ml dog"


def sector_of(title, outcome="", event_slug="", price=None, category="Sports"):
    if category in NONSPORTS:
        return category.lower()
    return f"{sport_of(event_slug)} {bet_type(title, outcome, price)}"


def coarse(sector):
    """The level the current backtest data has: over/under -> total, spread fav/dog -> spread."""
    s = re.sub(r" (over|under)$", " total", sector)
    return re.sub(r" spread (fav|dog)$", " spread", s)


def off_set(state_dir):
    try:
        return set(json.load(open(os.path.join(state_dir, "sectors.json"))).get("off", []))
    except (OSError, ValueError):
        return set()
