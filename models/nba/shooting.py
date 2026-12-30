"""NBA totals from season-to-date shooting, pace, turnovers, rebounding and ratings: where will the score land against the opening over/under?
Everything is measured against the league average at the time, so seasons with different styles can be mixed. Used by paper.py (tags 6 to 8).
Usage: python models/nba/shooting.py   (refits on 2012-2026 and rewrites MODEL; that starts a new test)"""
import gzip, json
import numpy as np, pandas as pd

MODEL = "data/nba/shooting_model.json.gz"
CUT, HIGH = 1.211, 1.534   # the most confident 20% and 10% of picks when each season 2014-2026 was predicted from earlier seasons only

FACTORS = ["pace", "three_rate", "three_pct", "two_pct", "tov", "oreb", "ft_rate", "ft_pct"]
OWN = FACTORS + ["eff"]
LAG, MIN, SHRINK = 2, 10, 5   # days: openers go up the day before, so last night's game is never used. Games each team needs. Average games mixed in


def team_games(G, B):
    """One row per team per finished game: its own numbers, and al_ = what it allowed."""
    C = dict(field_goals_made="fgm", field_goals_attempted="fga", three_point_field_goals_made="fg3m", three_point_field_goals_attempted="fg3a", free_throws_made="ftm", free_throws_attempted="fta",
             offensive_rebounds="oreb_n", defensive_rebounds="dreb", turnovers="tov_n", points="pts")
    b = B.groupby(["game_id", "team_id"], as_index=False)[list(C)].sum().rename(columns=C); b = b[b.fga > 40]
    b = b.merge(b.rename(columns={c: "o_" + c for c in b.columns if c != "game_id"}), on="game_id"); b = b[b.team_id != b.o_team_id]
    p, q = b.fga + .44 * b.fta - b.oreb_n + b.tov_n, b.o_fga + .44 * b.o_fta - b.o_oreb_n + b.o_tov_n
    b["pace"] = (p + q) / 2; b["three_rate"] = b.fg3a / b.fga; b["three_pct"] = b.fg3m / b.fg3a.clip(lower=1); b["two_pct"] = (b.fgm - b.fg3m) / (b.fga - b.fg3a).clip(lower=1)
    b["tov"], b["oreb"] = b.tov_n / p, b.oreb_n / (b.oreb_n + b.o_dreb).clip(lower=1); b["ft_rate"], b["ft_pct"] = b.fta / b.fga, b.ftm / b.fta.clip(lower=1); b["eff"] = b.pts / b.pace
    b = b[["game_id", "team_id", "o_team_id", *OWN]]
    b = b.merge(b[["game_id", "team_id", *OWN]].rename(columns={"team_id": "o_team_id", **{c: "al_" + c for c in OWN}}), on=["game_id", "o_team_id"])
    return b.merge(G[["game_id", "season", "date"]], on="game_id").sort_values(["date", "game_id"]).reset_index(drop=True)


def inputs(G, B, games, least=MIN):
    """games: game_id, season, date, home_id, away_id, line (the over/under to beat). Adds COLS, from games finished LAG+ days earlier. Rows without enough games are dropped."""
    t = team_games(G, B); cols = OWN + ["al_" + c for c in OWN if c != "pace"]
    day = t.groupby(["season", "date"])[OWN].agg(["sum", "size"]); lg = pd.DataFrame({c: day[c]["sum"] for c in OWN}).assign(k=day[OWN[0]]["size"]).groupby("season").cumsum()
    avg = lg[OWN].div(lg.k, axis=0).reset_index().sort_values("date")   # league average so far this season
    s = t[["team_id", "season", "date"]].copy(); q = [t.team_id, t.season]; s[cols] = t[cols].groupby(q).cumsum(); s["n"] = t.groupby(q).cumcount() + 1
    x = games.assign(asof=games.date - pd.Timedelta(days=LAG)).sort_values("asof")
    x = pd.merge_asof(x, avg.rename(columns={"date": "asof", **{c: "lg_" + c for c in OWN}}), on="asof", by="season")
    for w in ("home", "away"):
        x = pd.merge_asof(x, s.rename(columns={"date": "asof", "team_id": w + "_id", **{c: f"{w}_{c}" for c in cols + ["n"]}}).sort_values("asof"), on="asof", by=[w + "_id", "season"])
        for c in cols: x[f"{w}_{c}"] = (x[f"{w}_{c}"] - x[f"{w}_n"] * x["lg_" + c.removeprefix("al_")]) / (x[f"{w}_n"] + SHRINK)
    x = x[(x.home_n >= least) & (x.away_n >= least)].copy()
    for c in cols: x["s_" + c] = x["home_" + c] + x["away_" + c]
    a, b = x.home_eff + x.away_al_eff, x.away_eff + x.home_al_eff   # each offense against the defense it faces
    x["m_low"], x["m_high"] = np.minimum(a, b), np.maximum(a, b)
    x["level"] = x.line - 2 * x.lg_eff * x.lg_pace   # the line against an average game this season
    return x


COLS = ["s_" + c for c in OWN + ["al_" + c for c in OWN if c != "pace"]] + ["m_low", "m_high", "level"]


def fit(tr, y, alpha=1000):
    """Ridge and boosted trees on points over the line, averaged after scaling each to spread 1."""
    import lightgbm as lgb
    y = y.clip(-40, 40); mu, sd, base = tr[COLS].mean(), tr[COLS].std(), y.mean(); Z = ((tr[COLS] - mu) / sd).to_numpy()
    w = np.linalg.solve(Z.T @ Z + alpha * np.eye(len(COLS)), Z.T @ (y - base).to_numpy())
    t = lgb.train(dict(objective="regression", learning_rate=.04, num_leaves=8, min_data_in_leaf=150, lambda_l2=20, verbose=-1, seed=0, num_threads=1), lgb.Dataset(tr[COLS].to_numpy(), (y - base).to_numpy()), 120)
    M = dict(cols=COLS, mean=mu.tolist(), sd=sd.tolist(), w=w.tolist(), trees=t.model_to_string())
    M["scale"] = [float((Z @ w).std()), float(t.predict(tr[COLS].to_numpy()).std())]
    return M


def score(M, x):
    """Above 0 = over, below 0 = under. Bigger = more confident."""
    import lightgbm as lgb
    X = x[M["cols"]].astype(float); a = ((X - M["mean"]) / M["sd"]).to_numpy() @ np.array(M["w"]); b = lgb.Booster(model_str=M["trees"]).predict(X.to_numpy())
    return (a / M["scale"][0] + b / M["scale"][1]) / 2


def history(since=2012):
    import alternating as A
    G, B = A.load(since); L = pd.read_csv(f"{A.D}/lines_all.csv.gz").drop_duplicates("game_id")
    g = G.merge(L[["game_id", "open_total", "close_total"]], on="game_id").dropna(subset=["open_total"]).rename(columns={"open_total": "line"})
    x = inputs(G, B, g); x["y"] = x.home_score + x.away_score - x.line
    return x


if __name__ == "__main__":
    x = history(); x = x[x.season <= 2026]
    with gzip.open(MODEL, "wt") as f: json.dump(fit(x, x.y), f)
    print("fitted on", len(x), "games")
