"""Model "trust" for a trader's pick: the model's chance that the side they bought wins.
edge = trust - price paid; the model agrees with the pick when edge > 0. Paper/log only, never gates a trade.

NFL: models/nfl v1 + expected QB (project folder polymarket/models/nfl, preds in state/models/nfl_preds.csv).
Calibration fit on 2014-2019 only: margin = 0.89 x pred (sd 13.3), total = 18.09 + 0.598 x pred (sd 13.6).
Handles moneyline, full-game spread and full-game O/U. Everything else (props, halves, team totals) -> None."""
import math, re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import csv

NICK = {"Cardinals": "ARI", "Falcons": "ATL", "Ravens": "BAL", "Bills": "BUF", "Panthers": "CAR", "Bears": "CHI",
        "Bengals": "CIN", "Browns": "CLE", "Cowboys": "DAL", "Broncos": "DEN", "Lions": "DET", "Packers": "GB",
        "Texans": "HOU", "Colts": "IND", "Jaguars": "JAX", "Chiefs": "KC", "Rams": "LA", "Chargers": "LAC",
        "Raiders": "LV", "Dolphins": "MIA", "Vikings": "MIN", "Patriots": "NE", "Saints": "NO", "Giants": "NYG",
        "Jets": "NYJ", "Eagles": "PHI", "Steelers": "PIT", "Seahawks": "SEA", "49ers": "SF", "Buccaneers": "TB",
        "Titans": "TEN", "Commanders": "WAS"}
M_SLOPE, M_SD = 0.89, 13.3
T_A, T_B, T_SD = 18.09, 0.598, 13.6
PREDS = Path(__file__).resolve().parent.parent / "state" / "models" / "nfl_preds.csv"
_games = None


def phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def games():
    global _games
    if _games is None:
        _games = list(csv.DictReader(open(PREDS))) if PREDS.exists() else []
    return _games


def kickoff_utc(g):
    """nflverse gameday/gametime are US Eastern; Sep-early Nov EDT (UTC-4), else EST (UTC-5). Close enough for pre-game checks."""
    t = datetime.strptime(f"{g['gameday']} {g['gametime']}", "%Y-%m-%d %H:%M")
    dst = (t.month, t.day) < (11, 2) and t.month >= 3
    return (t + timedelta(hours=4 if dst else 5)).replace(tzinfo=timezone.utc)


def find_game(slug, teams):
    m = re.search(r"(\d{4}-\d\d-\d\d)", slug or "")
    if not m or not teams:
        return None
    d = datetime.strptime(m.group(1), "%Y-%m-%d").date()
    for g in games():
        gd = datetime.strptime(g["gameday"], "%Y-%m-%d").date()
        if abs((gd - d).days) <= 1 and teams <= {g["home_team"], g["away_team"]}:
            return g
    return None


def nfl_trust(title, outcome, slug):
    """-> dict(game_id, market, trust, kickoff) or None. title/outcome as Polymarket shows them."""
    title, outcome = (title or "").strip(), (outcome or "").strip()
    sp = re.fullmatch(r"Spread: (.+) \(([+-]?\d+(?:\.\d+)?)\)", title)
    ou = re.fullmatch(r"(.+) vs\. (.+): O/U (\d+(?:\.\d+)?)", title)
    ml = re.fullmatch(r"(.+) vs\. (.+)", title)
    if sp:
        fav, line = NICK.get(sp.group(1)), float(sp.group(2))
        side = NICK.get(outcome)
        g = find_game(slug, {fav, side} - {None}) if fav and side else None
    elif ou:
        a, b, line = NICK.get(ou.group(1)), NICK.get(ou.group(2)), float(ou.group(3))
        side = outcome if outcome in ("Over", "Under") else None
        g = find_game(slug, {a, b}) if a and b and side else None
    elif ml:
        a, b, side = NICK.get(ml.group(1)), NICK.get(ml.group(2)), NICK.get(outcome)
        g = find_game(slug, {a, b}) if a and b and side in (a, b) else None
    else:
        return None
    if g is None or not g.get("pred_margin"):
        return None
    home = float(g["pred_margin"]) * M_SLOPE

    def m_for(team):  # expected margin for `team`
        return home if team == g["home_team"] else -home
    if sp:
        p = phi((m_for(side) + line) / M_SD) if side == fav else phi((m_for(side) - line) / M_SD)
        market = "spread"
    elif ou:
        mu = T_A + T_B * float(g["pred_total"])
        p = phi((mu - line) / T_SD) if side == "Over" else phi((line - mu) / T_SD)
        market = "total"
    else:
        p, market = phi(m_for(side) / M_SD), "moneyline"
    return {"game_id": g["game_id"], "market": market, "trust": round(p, 4), "kickoff": kickoff_utc(g)}


def won(title, outcome, g):
    """1/0/None (push or unplayed) for a settled game row from nfl_preds.csv."""
    if not g.get("result"):
        return None
    res, tot = float(g["result"]), float(g["total"])
    sp = re.fullmatch(r"Spread: (.+) \(([+-]?\d+(?:\.\d+)?)\)", title)
    ou = re.search(r": O/U (\d+(?:\.\d+)?)$", title)
    if ou:
        d = tot - float(ou.group(1))
        return None if d == 0 else int((d > 0) == (outcome == "Over"))
    side = NICK[outcome]
    m = res if side == g["home_team"] else -res
    if sp:
        fav, line = NICK[sp.group(1)], float(sp.group(2))
        m = m + line if side == fav else m - line
    return None if m == 0 else int(m > 0)
