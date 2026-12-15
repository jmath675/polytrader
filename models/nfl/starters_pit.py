"""#2: the QB expected to start, as known before the game (no look-ahead).
Rule: last game's starter, unless the final injury report lists him Out/Doubtful that week, then the next QB on the depth chart
who isn't Out/Doubtful. First game of a season: depth-chart QB1. Depth charts: weekly files up to 2024; from 2025, timestamped
daily snapshots (use the latest snapshot at least 1 day before the game). Falls back to the previous starter."""
import glob, pandas as pd
g = pd.read_csv("raw/games.csv", parse_dates=["gameday"]); g = g[g.season >= 2012]
inj = pd.concat(pd.read_csv(f, usecols=["season", "team", "week", "gsis_id", "position", "report_status"]) for f in sorted(glob.glob("raw/inj_*.csv")))
out = set(map(tuple, inj[inj.report_status.isin(["Out", "Doubtful"])][["season", "week", "team", "gsis_id"]].values))
old = pd.concat(pd.read_csv(f"raw/dc_{y}.csv", usecols=["season", "club_code", "week", "depth_team", "position", "gsis_id"]) for y in range(2012, 2025))
old = old[old.position == "QB"].sort_values("depth_team")
oldq = {k: list(d.gsis_id.drop_duplicates()) for k, d in old.groupby(["season", "week", "club_code"])}
new = pd.concat(pd.read_csv(f"raw/dc_{y}.csv", usecols=["dt", "team", "gsis_id", "pos_abb", "pos_rank"]) for y in (2025, 2026))
new = new[new.pos_abb == "QB"].copy(); new["dt"] = pd.to_datetime(new.dt).dt.tz_localize(None)
snaps = {t: d.sort_values(["dt", "pos_rank"]) for t, d in new.groupby("team")}
def chart(season, week, team, day):
    if season <= 2024:
        for w in (week, week - 1):
            if (season, w, team) in oldq: return oldq[(season, w, team)]
        return []
    s = snaps.get(team)
    if s is None: return []
    s = s[s.dt <= day - pd.Timedelta(days=1)]
    if s.empty: return []
    last = s[s.dt == s.dt.max()].sort_values("pos_rank")
    return list(last.gsis_id.drop_duplicates())
long = pd.concat([g[["game_id", "season", "week", "gameday", "home_team", "home_qb_id"]].rename(columns={"home_team": "team", "home_qb_id": "qb"}).assign(side="home"),
                  g[["game_id", "season", "week", "gameday", "away_team", "away_qb_id"]].rename(columns={"away_team": "team", "away_qb_id": "qb"}).assign(side="away")]).sort_values(["gameday", "game_id"])
long["prev_qb"] = long.groupby("team").qb.shift(); long["prev_season"] = long.groupby("team").season.shift()
exp, how = [], []
for r in long.itertuples():
    ch = [q for q in chart(r.season, r.week, r.team, r.gameday) if (r.season, r.week, r.team, q) not in out]
    if r.season >= 2025 and ch and r.prev_qb == r.prev_qb and r.prev_qb not in ch[:1] and (r.season, r.week, r.team, r.prev_qb) not in out and r.prev_season == r.season:
        e, h = ch[0], "chart demoted prev"                                    # 2025+: chart moved last starter off QB1 before the game
    elif r.prev_season != r.season or pd.isna(r.prev_qb): e, h = (ch[0], "chart wk1") if ch else (r.prev_qb, "prev")
    elif (r.season, r.week, r.team, r.prev_qb) in out: e, h = (ch[0], "injury->chart") if ch else (None, "unknown")
    else: e, h = r.prev_qb, "prev"
    exp.append(e); how.append(h)
long["exp_qb"], long["how"] = exp, how
long["correct"] = long.exp_qb == long.qb
print(long[long.season >= 2014].groupby("how").correct.agg(["size", "mean"]).round(3))
print("overall accuracy", round(long[long.season >= 2014].correct.mean(), 3))
w = long.pivot_table(index="game_id", columns="side", values="exp_qb", aggfunc="first")
w.columns = [f"{c}_qb_exp" for c in w.columns]; w.reset_index().to_csv("data/expected_qb.csv", index=False)
