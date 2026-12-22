"""Weather, home/road and team-stat NFL angles against closing spreads, totals and moneylines, 1999-now.
Each rule's direction comes from 1999-2016 only and is judged on 2017-now. Team stats use earlier games only.
Worth having: 53%+ in the judged games (moneylines: +2c a contract), p < .05 / number of rules, and above break-even in all 3 eras.
Weather is what was recorded at the game, not a forecast, so weather results are a best case.
Usage: python models/nfl/tests/nfl_angles.py   -> nfl_angles_results.csv  (rebuilding the two data files needs pyarrow, fsspec, aiohttp)"""
import math, os
import numpy as np, pandas as pd
from nfl_spots import BE, DATA, HERE, PRIOR, SPLIT, load, p_above

EXTRA, WEATHER = DATA + "team_extra.csv.gz", DATA + "weather.csv.gz"
MOVED = {"OAK": "LV", "SD": "LAC", "STL": "LA"}
FEE = 0.0695
ERAS = [(1999, 2007), (2008, 2016), (2017, 2026)]
# name: (numerator, denominator, 1 if more is better for the offense)
STATS = {"early-down EPA": ("ed_epa", "ed_n"), "3rd/4th-down EPA": ("ld_epa", "ld_n"), "close-game EPA": ("ng_epa", "ng_n"),
         "special teams EPA": ("st_epa", "g"), "3rd-down rate": ("c3", "a3"), "red-zone TD rate": ("rztd", "rz"),
         "red-zone trips": ("rz", "g"), "4th-down tries": ("go4", "g"), "pass rate over expected": ("poe", "poe_n")}


def pull(y):
    """One season of play-by-play, only the columns needed -> (team-game stats, weather text)."""
    import fsspec
    k = ["game_id", "season", "week", "posteam"]
    cols = k + ["weather", "down", "epa", "play_type", "special", "third_down_converted", "third_down_failed", "fourth_down_converted",
                "fourth_down_failed", "pass_oe", "yardline_100", "drive", "fixed_drive_result", "wp"]
    fs = fsspec.filesystem("http", block_size=1 << 20, client_kwargs={"trust_env": True})
    with fs.open(f"https://github.com/nflverse/nflverse-data/releases/download/pbp/play_by_play_{y}.parquet") as f:
        p = pd.read_parquet(f, columns=cols)
    sky = p.groupby("game_id").weather.first()
    p = p[p.posteam.fillna("") != ""]
    run = p.play_type.isin(["pass", "run"])
    out = p[k].assign(st_epa=p.epa.where(p.special == 1), c3=p.third_down_converted, a3=p.third_down_converted + p.third_down_failed,
                      go4=p.fourth_down_converted + p.fourth_down_failed, poe=p.pass_oe, poe_n=p.pass_oe.notna().astype(int))
    for name, m in (("ed", p.down.isin([1, 2])), ("ld", p.down.isin([3, 4])), ("ng", p.wp.between(.1, .9))):
        out[name + "_n"], out[name + "_epa"] = (run & m).astype(int), p.epa.where(run & m)
    d = p[p.yardline_100 <= 20].drop_duplicates(["game_id", "posteam", "drive"])
    rz = d.assign(rz=1, rztd=(d.fixed_drive_result == "Touchdown").astype(int)).groupby(["game_id", "posteam"])[["rz", "rztd"]].sum()
    return out.groupby(k).sum().reset_index().merge(rz.reset_index(), "left", ["game_id", "posteam"]).fillna({"rz": 0, "rztd": 0}), sky


def build():
    got = [pull(y) for y in range(1999, 2027)]
    pd.concat([a for a, _ in got]).round(3).to_csv(EXTRA, index=False)
    pd.concat([b for _, b in got]).reset_index().to_csv(WEATHER, index=False)


def games():
    g = pd.read_csv(DATA + "games.csv.gz", low_memory=False)
    g = g[g.result.notna() & g.spread_line.notna()].merge(pd.read_csv(WEATHER), "left", "game_id")
    text = g.weather.fillna("")
    out = g.roof == "outdoors"
    # the schedule file fills weather in late, so take gaps from the play-by-play text
    g["temp"] = g.temp.fillna(text.str.extract(r"Temp: (-?\d+)")[0].astype(float)).where(out)
    g["wind"] = g.wind.fillna(text.str.extract(r"Wind: [^,]*?(\d+) ?mph", flags=2)[0].astype(float)).where(out)
    sky = text.str.split("Temp:").str[0].str.lower()
    maybe = sky.str.contains(r"chance|%|possib|no rain|late|early|threat")
    g["snow"] = out & sky.str.contains("snow|flurr") & ~maybe
    g["wet"] = out & sky.str.contains("rain|shower|snow|flurr|drizzle|storm") & ~maybe
    g["surf"] = np.where(g.surface.isna(), None, np.where(g.surface.fillna("").str.strip().isin(["grass", "dessograss"]), "grass", "turf"))
    return g.replace({"home_team": MOVED, "away_team": MOVED})


def stats(L):
    """Pre-game team rates for offense (O) and allowed (D): earlier games this season plus last season as PRIOR games."""
    x = pd.read_csv(EXTRA).rename(columns={"posteam": "team"}).replace({"team": MOVED}).assign(g=1)
    base = sorted({c for p in STATS.values() for c in p})
    d = L[["game_id", "season", "week", "date", "team", "opp"]].merge(x[["game_id", "team"] + base], on=["game_id", "team"])
    d = d.merge(x[["game_id", "team"] + base].rename(columns={"team": "opp"}), on=["game_id", "opp"], suffixes=("_o", "_d")).sort_values("date")
    cols = [c + s for c in base for s in ("_o", "_d")]
    k = d.groupby(["team", "season"])
    last = k[cols].mean().reset_index().assign(season=lambda t: t.season + 1)
    tot = k[cols].cumsum() - d[cols] + PRIOR * d[["team", "season"]].merge(last, "left", ["team", "season"])[cols].set_index(d.index)
    for name, (a, b) in STATS.items():
        for s in "OD":
            d[f"{s} {name}"] = tot[f"{a}_{s.lower()}"] / tot[f"{b}_{s.lower()}"].where(lambda v: v > 0)
    names = [c for c in d if c[:2] in ("O ", "D ")]
    d = d[k.cumcount() >= 3]
    d[names] = d.groupby(["season", "week"])[names].rank(pct=True)
    return d[["game_id", "team"] + names]


def table():
    L, g = load(), games()
    L = L.merge(g[["game_id", "temp", "wind", "wet", "snow", "surf", "roof", "location", "total_line", "game_type"]], on="game_id")
    home = L[L.home & (L.location == "Home")]
    own = home.groupby(["team", "season"]).agg(own_surf=("surf", lambda s: s.mode().iloc[0] if s.notna().any() else None),
                                             own_dome=("roof", lambda s: (s != "outdoors").mean() > .5)).reset_index()
    L = L.merge(own, "left", ["team", "season"]).sort_values(["date", "game_id"]).reset_index(drop=True)
    k = L.groupby(["team", "season"])
    L["n"] = k.cumcount()
    L["prev2_home"] = k.home.shift(2)
    L["home_no"] = L.home.astype(int).groupby([L.team, L.season]).cumsum()
    y = k.agg(last_wins=("margin", lambda m: (m > 0).mean()), last_ats=("ats", lambda m: (m > 0).mean()), last_pts=("margin", "mean")).reset_index()
    L = L.merge(y.assign(season=y.season + 1), "left", ["team", "season"])
    for spot in (True, False):  # each team's cover margin over its last 16 home (road) games
        d = L[L.home == spot]
        L.loc[d.index, "split_ats"] = d.groupby("team").ats.transform(lambda s: s.shift().rolling(16).mean())
        L.loc[d.index, "split_tot"] = d.groupby("team").over.transform(lambda s: s.shift().rolling(16).mean())
    L = L.merge(stats(L), "left", ["game_id", "team"])
    keep = ["split_ats", "split_tot", "last_wins", "last_ats", "last_pts", "own_dome"] + [c for c in L if c[:2] in ("O ", "D ")]
    return L.merge(L[["game_id", "team"] + keep].rename(columns={"team": "opp", **{c: "opp " + c for c in keep}}), on=["game_id", "opp"])


def rules(L):
    """name -> (group, bets, result): result > 0 wins the named bet, 0 is a push."""
    reg, H, dog, windy = L.game_type == "REG", L.home & (L.location == "Home"), L.line < 0, L.wind >= 15
    one, month, under = L.home, L.date.str[5:7], -L.over
    R = {}
    def tot(n, m): R[n + ": under"] = ("weather" if "home" not in n and "red" not in n and "pass" not in n else "stats", m & one, under)
    def side(grp, n, m): R[n] = (grp, m, L.ats)
    tot("wind 10-14", L.wind.between(10, 14)); tot("wind 15+", windy); tot("wind 20+", L.wind >= 20)
    tot("wind 15+, total 44 or more", windy & (L.total_line >= 44)); tot("wind 15+, total under 40", windy & (L.total_line < 40))
    tot("wind 10+ and 35F or colder", (L.wind >= 10) & (L.temp <= 35)); tot("calm, wind 0-4", L.wind <= 4)
    tot("rain or snow", L.wet); tot("snow", L.snow); tot("rain or snow with wind 10+", L.wet & (L.wind >= 10))
    tot("85F or hotter", L.temp >= 85); tot("32F or colder", L.temp <= 32); tot("outdoors in September", (L.roof == "outdoors") & (month == "09"))
    side("weather", "wind 15+: dog", windy & dog); side("weather", "wind 15+: 7+ dog", windy & (L.line <= -7))
    side("weather", "rain or snow: dog", L.wet & dog); side("weather", "rain or snow: home team", L.wet & H)
    side("weather", "32F or colder: home team", (L.temp <= 32) & H); side("weather", "85F or hotter: home team", (L.temp >= 85) & H)
    side("weather", "85F or hotter: dog", (L.temp >= 85) & dog)
    side("weather", "wind 15+: visitor from a dome", windy & ~L.home & (L.own_dome == True))  # noqa: E712
    side("weather", "rain or snow: visitor from a dome", L.wet & ~L.home & (L.own_dome == True))  # noqa: E712
    poe, opoe = L["O pass rate over expected"], L["opp O pass rate over expected"]
    side("weather", "wind 15+: the more run-heavy team (30+ ranks)", windy & (opoe - poe >= .3))
    side("weather", "rain or snow: the more run-heavy team (30+ ranks)", L.wet & (opoe - poe >= .3))
    side("home/road", "home team", H); side("home/road", "home favorite", H & (L.line > 0)); side("home/road", "home dog in the division", H & dog & L["div"])
    side("home/road", "Denver at home", H & (L.team == "DEN")); side("home/road", "Denver at home, Sep-Oct", H & (L.team == "DEN") & month.isin(["09", "10"]))
    side("home/road", "grass team on turf (road)", ~L.home & (L.own_surf == "grass") & (L.surf == "turf"))
    side("home/road", "turf team on grass (road)", ~L.home & (L.own_surf == "turf") & (L.surf == "grass"))
    side("home/road", "dome team outdoors (road)", ~L.home & (L.own_dome == True) & (L.roof == "outdoors"))  # noqa: E712
    side("home/road", "neutral-site favorite", (L.location == "Neutral") & (L.line > 0)); side("home/road", "first home game", H & (L.home_no == 1))
    side("home/road", "home after 2 road games", H & (L.prev_home == False) & (L.prev2_home == False))  # noqa: E712
    side("home/road", "third straight home game", H & (L.prev_home == True) & (L.prev2_home == True))  # noqa: E712
    side("home/road", "home/road split: 3+ better vs the spread, last 16", L.split_ats - L["opp split_ats"] >= 3)
    side("home/road", "good home team vs bad road team (both 2+ vs the spread)", H & (L.split_ats >= 2) & (L["opp split_ats"] <= -2))
    tot("home/road total splits both 2+ over", (L.split_tot >= 2) & (L["opp split_tot"] >= 2)); early = reg & (L.week <= 4)
    side("last season", "weeks 1-4: 11+ win team", early & (L.last_wins >= .68)); side("last season", "weeks 1-4: 5 or fewer wins", early & (L.last_wins <= .32))
    side("last season", "weeks 1-4: 60%+ vs the spread", early & (L.last_ats >= .6)); side("last season", "weeks 1-4: 40% or less vs the spread", early & (L.last_ats <= .4))
    lucky = L.last_wins - .5 - L.last_pts * .03  # about 3 points a game = 1.6 wins
    side("last season", "weeks 1-6: won more than their points earned", reg & (L.week <= 6) & (lucky >= .1))
    for s in STATS:
        edge = L["O " + s] + L["opp D " + s] - L["opp O " + s] - L["D " + s]
        side("stats", f"{s}: biggest edge (top 10%)", edge >= edge[L.season < SPLIT].quantile(.9))
    hot = L["O 3rd/4th-down EPA"] - L["O early-down EPA"]
    side("stats", "3rd-down EPA far above early-down EPA (luck)", hot >= .4); side("stats", "3rd-down EPA far below early-down EPA (luck)", hot <= -.4)
    for s in ("red-zone TD rate", "pass rate over expected"):
        both = L["O " + s] + L["opp O " + s]
        tot(f"{s}: both offenses high", both >= 1.4); tot(f"{s}: both offenses low", both <= .6)
    return R


def moneylines(g):
    h, a = (np.where(o < 0, -o / (100 - o), 100 / (100 + o)) for o in (g.home_moneyline, g.away_moneyline))
    d = pd.concat([pd.DataFrame({"season": g.season, "home": s, "p": p / (h + a), "tie": g.result == 0, "won": sign * g.result > 0})
                   for s, p, sign in ((True, h, 1), (False, a, -1))]).dropna(subset="p")
    d["gain"] = np.where(d.tie, .5, d.won) - d.p - FEE * d.p * (1 - d.p)
    d["fade"] = -(np.where(d.tie, .5, d.won) - d.p) - FEE * d.p * (1 - d.p)
    b = lambda lo, hi: d.p.between(lo, hi)  # noqa: E731
    return d, {"moneyline 80%+": b(.8, 1), "moneyline 65-80%": b(.65, .8), "moneyline 50-65%": b(.5, .65), "moneyline under 20%": b(0, .2),
               "home dog moneyline": d.home & (d.p < .5), "road dog moneyline 35-50%": ~d.home & b(.35, .4999)}


def selfcheck(L):
    a = L[L.game_id == "2023_01_DET_KC"].set_index("team")
    assert a.ats["DET"] == 5 and a.over["DET"] == -12, "DET +4 won 21-20, total 53"
    assert (L.groupby("game_id").ats.sum().abs() < 1e-9).all() and not L[L.roof == "dome"].wind.notna().any()
    assert not L.game_id.duplicated(keep=False).sum() % 2 and L.groupby("game_id").size().eq(2).all()
    x = L[(L.team == "KC") & L.home].iloc[16:18]
    prior = L[(L.team == "KC") & L.home].ats
    assert abs(x.split_ats.iloc[0] - prior.iloc[:16].mean()) < 1e-9, "splits must use earlier games only"


if __name__ == "__main__":
    if not os.path.exists(EXTRA):
        build()
    L = table()
    selfcheck(L)
    rows = []
    for name, (grp, m, res) in rules(L).items():
        d = pd.DataFrame({"season": L.season, "r": res})[m.fillna(False).astype(bool) & (res != 0)]
        w = d.r > 0
        old = d.season < SPLIT
        fade = w[old].mean() < .5
        w = ~w if fade else w
        era = [w[d.season.between(*e)].mean() for e in ERAS]
        n, k = int((~old).sum()), int(w[~old].sum())
        rows.append(dict(group=grp, rule=("fade: " if fade else "") + name, found_n=int(old.sum()), found=w[old].mean(), n=n, judged=k / max(n, 1), p=p_above(k, n),
                         era1=era[0], era2=era[1], all_n=len(d), all=w.mean(), winning_seasons=(w.groupby(d.season).mean() > BE).mean(), lasting=all(e > BE for e in era)))
    d, M = moneylines(games())
    for name, m in M.items():
        x = d[m]
        old = x.season < SPLIT
        fade = x.gain[old].mean() < x.fade[old].mean()
        v = x.fade if fade else x.gain
        j = v[~old]
        rows.append(dict(group="moneyline (c per contract)", rule=("fade: " if fade else "") + name, found_n=int(old.sum()), found=v[old].mean(), n=len(j), judged=j.mean(),
                         p=.5 * math.erfc(j.mean() / (j.std() / len(j) ** .5) / 2 ** .5), all_n=len(v), all=v.mean(),
                         winning_seasons=(v.groupby(x.season).mean() > 0).mean(), lasting=bool(v[old].mean() > 0 and j.mean() > 0)))
    R = pd.DataFrame(rows)
    ml = R.group.str.startswith("money")
    R["passes"] = R.lasting & (R.judged >= np.where(ml, .02, .53)) & (R.p < .05 / len(R))
    R.sort_values("p").round(4).to_csv(HERE + "/nfl_angles_results.csv", index=False)
    print(f"{len(R)} rules: {R.passes.sum()} pass, {(R.p < .05).sum()} have p<.05 (luck gives about {.05 * len(R):.0f}), {R.lasting.sum()} beat break-even in every era")
    print(R[R.lasting | (R.p < .05)].sort_values("p").drop(columns=["group", "passes", "all_n"]).round(3).to_string(index=False))
