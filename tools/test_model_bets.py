"""Checks for models/model_bets.py: sides, settlement, P&L and the rule definitions. No network."""
import json, os, sys
import pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from models import model_bets as M

# cover probability: a 5-point model favorite is 50/50 at -5, better than that at -3
assert abs(M.p_cover(5, -5) - 0.5) < 1e-9 and M.p_cover(5, -3) > 0.5 > M.p_cover(5, -7)

# settlement and P&L after the fee
now, bet = pd.Timestamp("2026-12-23T00:00Z"), {"start_utc": "2026-12-22T20:00Z", "side": "1", "price": "0.5", "status": "open"}
mk = lambda a, b, closed=True: {"closed": closed, "outcomePrices": json.dumps([a, b])}
b = dict(bet); M.settle(b, mk("0", "1"), now); assert b["status"] == "won" and abs(b["pnl"] - (0.5 - 0.0695 / 4)) < 1e-4
b = dict(bet); M.settle(b, mk("1", "0"), now); assert b["status"] == "lost" and abs(b["pnl"] + (0.5 + 0.0695 / 4)) < 1e-4
b = dict(bet); M.settle(b, mk("0.5", "0.5"), now); assert b["status"] == "void" and b["payout"] == 0.5
b = dict(bet); M.settle(b, mk("0.2", "0.8"), now); assert b["status"] == "open"
b = dict(bet); M.settle(b, mk("0", "1", False), now); assert b["status"] == "open"
b = dict(bet, start_utc="2026-12-23T05:00Z"); M.settle(b, {"bestBid": 0.40, "bestAsk": 0.42}, now)
assert b["status"] == "open" and b["last_mid"] == 0.59

# ladder: one rung 10c too cheap is the one bought, on the right side, whichever team it is listed under
def R(h, s, home):
    return {"kind": "spreads", "home": home, "line": -h if home else h, "mid": s if home else 1 - s}
curve = lambda h: 1 / (1 + 2.718281828 ** (0.13 * (h - 3)))
for home in (True, False):
    rs = [R(h + .5, curve(h + .5), True) for h in range(-8, 14)]
    rs.append(R(3.5, curve(3.5) - 0.10, home))   # P(home margin > 3.5) is priced too low: buy the home side
    got = M.ladder(rs)
    assert len(got) == 1 and got[0][0] is rs[-1] and got[0][1] == (0 if home else 1), (home, got)

# lookahead: 7+ favorite, non-division now, division game next -> the dog
S = pd.DataFrame([dict(season=2026, gameday="2026-12-20", home_team="KC", away_team="NYG", div_game=0, spread_line=9.0),
                  dict(season=2026, gameday="2026-12-27", home_team="LV", away_team="KC", div_game=1, spread_line=-3.0)])
assert M.lookahead(S.iloc[0], S) == "away" and M.lookahead(S.iloc[1], S) is None
assert M.lookahead(S.iloc[0].copy().replace(9.0, 6.5), S) is None

# returners: Questionable after two weeks Out counts; one week Out does not
inj = pd.DataFrame([dict(game_type="REG", week=w, team="KC", gsis_id=i, report_status=s) for i, w, s in
                    (("a", 8, "Out"), ("a", 9, "Out"), ("a", 10, "Questionable"), ("b", 9, "Out"), ("b", 10, "Questionable"))])
sn = pd.DataFrame([dict(game_type="REG", season=2026, week=w, pfr_player_id=p, offense_pct=.8, defense_pct=0) for p in "AB" for w in (6, 7)])
ids = pd.DataFrame({"gsis_id": ["a", "b"], "pfr_id": ["A", "B"]})
assert abs(M.returners(2026, 10, inj, sn, ids)["KC"] - 0.8) < 1e-9

# special teams: ranks come from earlier weeks only, the better unit gets the positive edge, no rating before 3 games
teams, sched, st = list("ABCD"), [], []
for wk, pairs in ((1, ("AB", "CD")), (2, ("AC", "BD")), (3, ("AD", "BC")), (4, ("AD", "BC"))):
    for season in (2025, 2026):
        for h, a in pairs:
            gid = f"{season}_{wk}_{h}{a}"
            sched.append(dict(game_id=gid, season=season, week=wk, home_team=h, away_team=a))
            st += [dict(game_id=gid, season=season, week=wk, posteam=t, st_epa=3.0 - teams.index(t)) for t in (h, a)]
sched, st = pd.DataFrame(sched), pd.DataFrame(st)
e = M.special_edges(st, sched, 2026, 4)
assert e["A"] == -e["D"] > 0 and e["B"] == -e["C"] > 0 and e["A"] > e["B"], e
late = (st.season == 2026) & (st.week == 4)
assert M.special_edges(st.assign(st_epa=st.st_epa.mask(late, -99)), sched, 2026, 4) == e, "this week's games must not count"
assert M.special_edges(st, sched, 2026, 3) == {}

# weather under: average wind 10+ mph or 1+ mm of rain over the kickoff hour and the next three, also past midnight UTC
kick = pd.Timestamp("2026-12-28T22:20Z")
def W(wind, rain):   # calm and dry except the four game hours; storms just outside them must not count
    t = [x.strftime("%Y-%m-%dT%H:00") for x in pd.date_range("2026-12-28", periods=48, freq="h")]
    return {"time": t, "wind_speed_10m": [40] * 22 + wind + [40] * 22, "precipitation": [9] * 22 + rain + [9] * 22}
dry = [0] * 4
assert M.weather_under(W([8, 12, 12, 8], dry), kick) and not M.weather_under(W([14, 9, 8, 8], dry), kick)
assert M.weather_under(W([2] * 4, [0, .5, .5, 0]), kick) and not M.weather_under(W([2] * 4, [0, .4, .5, 0]), kick)

# summary: win rate and cents per rule; the bettable row drops bets whose real ask ate the model's edge
row = lambda price, st, pnl: dict(rule="cbb_early", status=st, event_slug=str(price), price=price, pnl=pnl, model_p="0.62", mid="0.5", last_mid="0.53")
s = {r["rule"]: r for r in M.summarize([row("0.5", "won", "0.48"), row("0.7", "lost", "-0.71")])}
assert s["cbb_early"]["win_rate"] == 0.5 and s["cbb_early"]["cents"] == -11.5 and s["cbb_early"]["move_cents"] == 3.0
assert s["cbb_early_bettable"]["settled"] == 1 and s["cbb_early_bettable"]["win_rate"] == 1.0
assert s["cbb_early_v3_bettable"]["settled"] == 0   # the two CBB models keep separate records
print("model_bets ok")
