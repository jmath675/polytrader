"""NFL matchup edges (rush/pass offense vs defense) and coach/QB records against the closing spread, overall and by spot.
Matchup rules: direction and cut-offs come from 1999-2016, judged on 2017-now. Coach/QB rules: each bet uses only earlier games.
Worth having: 53%+ in the judged games and p < .05 / number of rules. Break-even 51.74%. Spreads and totals are closing lines.
Usage: python models/nfl/tests/nfl_spots.py            -> nfl_spots_results.csv (rules), nfl_spots_people.csv (records of current coaches/QBs)"""
import math, os
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "../../../data/nfl/")
YARDS = DATA + "team_yards.csv.gz"
SPLIT, BE, FIRST, LAST = 2017, 0.5 + 0.0695 * 0.25, 1999, 2026
RAW = ["attempts", "passing_yards", "passing_epa", "sacks_suffered", "sack_yards_lost", "passing_interceptions", "passing_20",
       "carries", "rushing_yards", "rushing_epa", "rushing_20"]
RATES = {"rush yards per game": ("rushing_yards", "g"), "rush yards per carry": ("rushing_yards", "carries"),
         "rush EPA per carry": ("rushing_epa", "carries"), "pass yards per game": ("net_pass", "g"),
         "pass yards per dropback": ("net_pass", "drops"), "pass EPA per dropback": ("passing_epa", "drops"),
         "sack rate": ("sacks_suffered", "drops"), "20+ yard plays per game": ("big", "g")}
PRIOR = 4  # last season counts as this many games


def p_above(w, n, p=BE):
    return 0.5 * math.erfc((w - n * p) / math.sqrt(2 * n * p * (1 - p))) if n else float("nan")


def record(r):
    r = r[r != 0]
    return len(r), int((r > 0).sum())


def load():
    if not os.path.exists(YARDS):
        url = "https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_%d.csv"
        pd.concat([pd.read_csv(url % y, usecols=["season", "week", "team", "game_id"] + RAW) for y in range(FIRST, LAST + 1)]).round(2).to_csv(YARDS, index=False)
    g = pd.read_csv(DATA + "games.csv.gz", low_memory=False)
    g = g[g.result.notna() & g.spread_line.notna()]
    sides = []
    for s, o, sign in (("home", "away", 1), ("away", "home", -1)):
        sides.append(pd.DataFrame({"game_id": g.game_id, "season": g.season, "week": g.week, "date": g.gameday, "team": g[s + "_team"], "opp": g[o + "_team"],
            "coach": g[s + "_coach"], "qb": g[s + "_qb_id"], "qb_name": g[s + "_qb_name"], "home": s == "home", "div": g.div_game == 1,
            "night": g.gametime.str[:2].astype(float) >= 19, "rest": g[s + "_rest"], "line": sign * g.spread_line,
            "margin": sign * g.result, "ats": sign * (g.result - g.spread_line), "over": g.total - g.total_line}))
    L = pd.concat(sides).replace({"team": {"OAK": "LV", "SD": "LAC", "STL": "LA"}, "opp": {"OAK": "LV", "SD": "LAC", "STL": "LA"}})
    L = L.sort_values(["date", "game_id"]).reset_index(drop=True)
    prev = L.groupby(["team", "season"])
    for c in ("margin", "ats", "home"):
        L["prev_" + c] = prev[c].shift()
    return L


def ratings(L):
    """Pre-game offense and defense (allowed) rates per team, from earlier games only."""
    y = pd.read_csv(YARDS).replace({"team": {"OAK": "LV", "SD": "LAC", "STL": "LA"}})
    y["g"], y["drops"] = 1, y.attempts + y.sacks_suffered
    y["net_pass"], y["big"] = y.passing_yards - y.sack_yards_lost.abs(), y.passing_20 + y.rushing_20
    base = sorted({c for pair in RATES.values() for c in pair})
    d = L[["game_id", "season", "week", "date", "team", "opp"]].merge(y[["game_id", "team"] + base], on=["game_id", "team"])
    d = d.merge(y[["game_id", "team"] + base].rename(columns={"team": "opp"}), on=["game_id", "opp"], suffixes=("_o", "_d")).sort_values("date")
    cols = [c + s for c in base for s in ("_o", "_d")]
    k = d.groupby(["team", "season"])
    before = k[cols].cumsum() - d[cols]
    last = k[cols].mean().reset_index()
    last["season"] += 1
    last = d[["team", "season"]].merge(last, on=["team", "season"], how="left")[cols].set_index(d.index)
    tot = before + PRIOR * last
    out = d[["game_id", "season", "week", "team"]].copy()
    for name, (a, b) in RATES.items():
        out["O " + name], out["D " + name] = tot[a + "_o"] / tot[b + "_o"], tot[a + "_d"] / tot[b + "_d"]
    out = out[k.cumcount() >= 3].dropna()
    names = [c for c in out if c[:2] in ("O ", "D ")]
    out[names] = out.groupby(["season", "week"])[names].rank(pct=True)  # rank within the week: league passing keeps rising
    return out.drop(columns=["season", "week"])


def matchup_rules(L):
    R = ratings(L)
    names = [c for c in R if c[:2] in ("O ", "D ")]
    m = L.merge(R, on=["game_id", "team"]).merge(
        R.rename(columns={"team": "opp", **{c: "opp " + c for c in names}}), on=["game_id", "opp"])
    found, rows = m.season < SPLIT, []

    def add(rule, pick, result):
        lo, wins = record(result[pick & found])
        n, w = record(result[pick & ~found])
        fade = wins / lo < 0.5
        w = n - w if fade else w
        rows.append(dict(kind="matchup", rule=("fade: " if fade else "") + rule, found_n=lo, found_hit=max(wins, lo - wins) / lo,
                         n=n, hit=w / n, p=p_above(w, n)))

    for s in RATES:
        O, D, oO, oD = m["O " + s], m["D " + s], m["opp O " + s], m["opp D " + s]
        good = -1 if s == "sack rate" else 1  # fewer sacks taken is the better offense
        edge, both = good * (O + oD - oO - D), good * (O + oD + oO + D)
        add(f"{s}: biggest net edge, bet spread", edge >= edge[found].quantile(.9), m.ats)
        q = {c: (good * v)[found].quantile([.25, .75]).tolist() for c, v in (("O", O), ("D", oD))}
        top = (good * O >= q["O"][1]) & (good * oD >= q["D"][1])
        add(f"{s}: top offense vs bottom defense, bet spread", top, m.ats)
        add(f"{s}: top offense vs bottom defense, bet over", top, m.over)
        add(f"{s}: bottom offense vs top defense, bet against", (good * O <= q["O"][0]) & (good * oD <= q["D"][0]), -m.ats)
        add(f"{s}: both sides high, bet over", (both >= both[found].quantile(.8)) & m.home, m.over)
    return rows


def spots(L):
    lost, won, home = L.prev_margin < 0, L.prev_margin > 0, L.prev_home == True  # noqa: E712 (NaN in week 1)
    road = L.prev_home == False  # noqa: E712
    return {"overall": L.margin.notna(), "home": L.home, "road": ~L.home, "favorite": L.line > 0, "underdog": L.line < 0,
            "home underdog": L.home & (L.line < 0), "road favorite": ~L.home & (L.line > 0), "off a loss": lost, "off a win": won,
            "off a home loss": lost & home, "off a home win": won & home, "off a road loss": lost & road, "off a road win": won & road,
            "off a 14+ loss": L.prev_margin <= -14, "off a 14+ win": L.prev_margin >= 14, "off a failed cover": L.prev_ats < 0,
            "off a bye": L.rest.between(12, 20), "short week": L.rest <= 5, "division game": L["div"], "night game": L.night}


def people_rules(L):
    rows, current = [], []
    for who in ("coach", "qb"):
        for spot, mask in spots(L).items():
            d = L[mask & (L.ats != 0) & L[who].notna()].copy()
            d["win"] = (d.ats > 0).astype(int)
            k = d.groupby(who).win
            n0, w0 = k.cumcount(), k.cumsum() - d.win
            rate = w0 / n0.where(n0 >= 20)
            bet = pd.concat([d[rate >= .57].win, 1 - d[rate <= .43].win])
            yrs = d.season[bet.index]
            tot = k.agg(["size", "sum"]).query("size >= 20")
            luck = ((tot["sum"] - tot["size"] / 2) ** 2 / (tot["size"] / 4)).mean()  # 1.0 = coin flips
            a, b = bet[yrs < SPLIT], bet[yrs >= SPLIT]
            rows.append(dict(kind=who, rule=f"follow 57%+ / fade 43%- records: {spot}", found_n=len(a), found_hit=a.mean(), n=len(b), hit=b.mean(),
                             p=p_above(b.sum(), len(b)), all_n=len(bet), all_hit=bet.mean(), spread_vs_luck=luck))
            for part, x in (("old", d[d.season < SPLIT]), ("new", d[d.season >= SPLIT])):
                d[part + "_n"], d[part + "_w"] = d[who].map(x.groupby(who).size()), d[who].map(x.groupby(who).win.sum())
            t = d.groupby(who).agg(name=("qb_name" if who == "qb" else "coach", "last"), last=("season", "max"), n=("win", "size"), covers=("win", "sum"),
                                   old_n=("old_n", "last"), old_w=("old_w", "last"), new_n=("new_n", "last"), new_w=("new_w", "last"))
            current.append(t.assign(who=who, spot=spot))
    return rows, pd.concat(current).fillna(0)


def selfcheck(L):
    a = L.groupby("game_id").ats.sum().abs().max()
    assert a == 0, "the two sides of a game must mirror"
    g = L[L.game_id == "2023_01_DET_KC"].set_index("team")  # DET +4 won 21-20
    assert g.ats["DET"] == 5 and g.ats["KC"] == -5
    assert L[(L.team == "DET") & (L.season == 2023)].prev_margin.iloc[1] == 1


if __name__ == "__main__":
    L = load()
    selfcheck(L)
    people, rec = people_rules(L)
    R = pd.DataFrame(matchup_rules(L) + people)
    R["passes"] = (R.found_hit > BE) & (R.hit >= .53) & (R.p < .05 / len(R))
    R.sort_values("p").round(4).to_csv(HERE + "/nfl_spots_results.csv", index=False)
    print(f"{len(R)} rules, {R.passes.sum()} pass; {(R.p < .05).sum()} have p<.05, luck alone gives about {.05 * len(R):.0f}")
    print(R.groupby("kind")[["n", "hit"]].agg({"n": "sum", "hit": "mean"}).round(3).to_string())
    old = rec[(rec.old_n >= 20) & (rec.old_w / rec.old_n >= .6) & (rec.new_n >= 5)]
    print(f"60%+ records through 2016: {len(old)}, {old.old_w.sum() / old.old_n.sum():.1%} then, {old.new_w.sum() / old.new_n.sum():.1%} on {old.new_n.sum():.0f} since")
    rec = rec[(rec["last"] == LAST) & (rec.n >= 20)].assign(hit=lambda x: x.covers / x.n)
    # shrunk: 100 coin-flip games added, so short records stay near 50%
    rec["shrunk"] = (rec.covers + 50) / (rec.n + 100)
    rec[["who", "name", "spot", "n", "covers", "hit", "shrunk"]].sort_values("shrunk", ascending=False).round(3).to_csv(HERE + "/nfl_spots_people.csv", index=False)
