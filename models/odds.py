"""Save each sportsbook's timestamped line moves (Action Network, free) -> data/odds/<league>/<US date>.csv.gz.
They keep the history for only about 3 days after a game, so this runs daily (book-odds workflow) and saves the last 3 finished days.
One row per price change: game, tip, home, away, book, market, side, t (UTC), line, odds (American).
Books: 15 = average of books, 30 = opener feed, 49/68/69/71/75/79 = single sportsbooks.
Usage: python models/odds.py"""
import datetime as dt, os, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests

API, OUT, BOOKS = "https://api.actionnetwork.com/web/v2", "data/odds", "15,30,49,68,69,71,75,79"
LEAGUES = {"cbb": ("ncaab", {"division": "D1"}), "nfl": ("nfl", {})}
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"


def get(path, **params):
    for i in range(4):
        try:
            r = S.get(f"{API}/{path}", params=params, timeout=30)
            if r.ok or r.status_code == 404:   # anything else (e.g. blocked) must fail the job, not look like a day with no games
                return r.json() if r.ok else {}
        except (requests.RequestException, ValueError):
            pass
        time.sleep(2 ** i)
    raise RuntimeError(path)


def rows(game, hist):
    """Flatten one game's history to rows, keeping pre-game changes to the full-game spread, total and moneyline."""
    name = {t["id"]: t["full_name"] for t in game["teams"]}
    base = {"game": game["id"], "tip": game["start_time"], "home": name[game["home_team_id"]], "away": name[game["away_team_id"]]}
    return [{**base, "book": int(b), "market": k, "side": o["side"], "t": h["updated_at"][:19], "line": h.get("value"), "odds": h["odds"]}
            for b, v in hist.items() for k in ("spread", "total", "moneyline") for o in v.get("event", {}).get(k, [])
            for h in o.get("history") or [] if h["updated_at"][:19] <= game["start_time"][:19]]


def pull(lg, day):
    path, extra = LEAGUES[lg]
    games = [g for g in get(f"scoreboard/{path}", bookIds=BOOKS, date=f"{day:%Y%m%d}", **extra)["games"] if g["markets"]]
    # the NFL board lists the whole week: keep the games played on this US date
    games = [g for g in games if (pd.Timestamp(g["start_time"]) - pd.Timedelta(hours=8)).date() == day]
    with ThreadPoolExecutor(4) as ex:
        out = [r for g, h in zip(games, ex.map(lambda g: get(f"markets/event/{g['id']}/history", bookIds=BOOKS), games)) for r in rows(g, h)]
    if out:
        pd.DataFrame(out).to_csv(f"{OUT}/{lg}/{day}.csv.gz", index=False)
    print(lg, day, len(games), "games played,", len(out), "line moves", flush=True)


if __name__ == "__main__":
    today = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=8)).date()
    for lg in LEAGUES:
        os.makedirs(f"{OUT}/{lg}", exist_ok=True)
        for n in (1, 2, 3):
            if not os.path.exists(f"{OUT}/{lg}/{today - dt.timedelta(n)}.csv.gz"):
                pull(lg, today - dt.timedelta(n))
