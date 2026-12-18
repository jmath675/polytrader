"""Player availability for CBB (the college version of the NFL QB-value upgrade).
Player value = Game Score per minute, season-to-date over earlier games only, shrunk toward replacement (100 phantom minutes).
Expected minutes = player's average minutes in his earlier games this season (regulars: 10+ min average, 3+ games,
and not already out for 3+ straight games: long absences are already in the team rating).
Two team adjustments per game, in points of team quality:
  avail_actual  : value of regulars who did NOT play this game (look-ahead: who played is known only at tip)
  avail_prev    : value of regulars who did not play the team's PREVIOUS game (known before the line opens)
Output: data/cbb/avail_<season>.csv.gz with event_id, team_id, avail_actual, avail_prev.
Usage: python models/cbb/players.py 2024 2025 ..."""
import sys, numpy as np, pandas as pd
D = "data/cbb"; K = 100.0; STREAK = 3

def made_att(s):
    s = s.astype(str).str.split("-", expand=True)
    return pd.to_numeric(s[0], errors="coerce").fillna(0), pd.to_numeric(s[1], errors="coerce").fillna(0)

def season(s):
    b = pd.read_csv(f"{D}/box_{s}.csv.gz", dtype={"athlete_id": str, "event_id": str, "team_id": str}, on_bad_lines="skip")
    b = b[b.athlete_id.notna() & (b.event_id != "event_id")].drop_duplicates(["event_id", "athlete_id"])
    g = pd.read_csv(f"{D}/espn_games_{s}.csv.gz", dtype={"event_id": str})[["event_id", "date"]]
    b = b.merge(g, on="event_id"); b["date"] = pd.to_datetime(b.date, utc=True)
    b["min"] = pd.to_numeric(b.MIN, errors="coerce").fillna(0)
    fgm, fga = made_att(b.FG); ftm, fta = made_att(b.FT)
    n = lambda c: pd.to_numeric(b[c], errors="coerce").fillna(0)
    b["gs"] = (n("PTS") + 0.4 * fgm - 0.7 * fga - 0.4 * (fta - ftm) + 0.7 * n("OREB") + 0.3 * n("DREB")
               + n("STL") + 0.7 * n("AST") + 0.7 * n("BLK") - 0.4 * n("PF") - n("TO"))
    b = b.sort_values("date")
    played = b[b["min"] > 0]
    repl = played.gs.sum() / played["min"].sum() * 0.5  # replacement level: half the average rate (bench-level guess)
    # team game list, so a player who sat out gets a 0-minute row for that game
    tg = b[["event_id", "team_id", "date"]].drop_duplicates().sort_values("date")
    roster = played.groupby(["team_id", "athlete_id"]).size().reset_index()[["team_id", "athlete_id"]]
    full = tg.merge(roster, on="team_id").merge(played[["event_id", "athlete_id", "min", "gs"]], on=["event_id", "athlete_id"], how="left")
    full[["min", "gs"]] = full[["min", "gs"]].fillna(0); full["p"] = full["min"] > 0
    full = full.sort_values(["team_id", "athlete_id", "date"])
    gp = full.groupby(["team_id", "athlete_id"])
    full["cmin"] = gp["min"].cumsum() - full["min"]; full["cgs"] = gp.gs.cumsum() - full.gs
    full["cgp"] = gp.p.cumsum() - full.p
    full["rate"] = (full.cgs + K * repl) / (full.cmin + K)
    full["exp_min"] = full.cmin / full.cgp.where(full.cgp > 0)
    full["value"] = (full.exp_min * (full.rate - repl)).fillna(0)
    full["regular"] = (full.exp_min >= 10) & (full.cgp >= 3)
    full["prev_p"] = gp.p.shift().fillna(True).astype(bool)
    # consecutive team games missed before this one: long absences are already in the team rating, so count only fresh ones
    run = (~full.p).astype(int); blk = (full.p | (gp.cumcount() == 0)).groupby([full.team_id, full.athlete_id]).cumsum()
    full["streak"] = run.groupby([full.team_id, full.athlete_id, blk]).cumsum().groupby([full.team_id, full.athlete_id]).shift().fillna(0)
    full["regular"] &= full.streak < STREAK
    full["miss_now"] = np.where(full.regular & ~full.p, full.value, 0)
    full["miss_prev"] = np.where(full.regular & ~full.prev_p, full.value, 0)
    a = full.groupby(["event_id", "team_id"]).agg(avail_actual=("miss_now", "sum"), avail_prev=("miss_prev", "sum")).reset_index()
    a[["avail_actual", "avail_prev"]] = -a[["avail_actual", "avail_prev"]].round(2)
    a.to_csv(f"{D}/avail_{s}.csv.gz", index=False)
    print(s, len(a), "team-games;", f"share with a regular out: {(a.avail_actual < 0).mean():.2f}; mean when out {a.avail_actual[a.avail_actual < 0].mean():.2f}")
    return a

if __name__ == "__main__":
    for s in [int(x) for x in sys.argv[1:]] or [2024, 2025, 2026, 2027]:
        season(s)
