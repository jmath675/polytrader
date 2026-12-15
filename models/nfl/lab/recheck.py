"""Re-check the five best overnight candidates: extra holdout 2012-2013 (never used), season-by-season consistency,
Polymarket 2026 T-3d, and a multiple-testing check (215 rules tested overnight)."""
import numpy as np, pandas as pd, math
from evaluate import G, _wins, _PM3
F = pd.read_csv("availability/features.csv")
EAST = {"ATL","BAL","BUF","CAR","CIN","CLE","DET","IND","JAX","MIA","NE","NYG","NYJ","PHI","PIT","TB","WAS"}
WEST = {"ARI","LA","LAC","LV","OAK","SD","STL","SF","SEA","DEN"}
c = {}
xr = F.h_ret - F.a_ret; c["Returning starters: bet team with more snap value back (diff >= 0.3)"] = (np.sign(xr) * (xr.abs() >= 0.3)).values
xd = F.h_DB - F.a_DB;  c["Secondary injuries: bet healthier DB group (diff >= 1)"] = (-np.sign(xd) * (xd.abs() >= 1)).values
rd = G.home_rest - G.away_rest; c["Away team with 3+ more rest days: bet away"] = np.where(rd <= -3, -1, 0)
hour = pd.to_numeric(G.gametime.str[:2], errors="coerce")
c["West Coast visitor at 1pm ET in the East: bet home"] = np.where(G.away_team.isin(WEST) & G.home_team.isin(EAST) & (hour == 13) & (G.location == "Home"), 1, 0)
sig_tot = np.where((G.wind >= 15) & ~G.roof.isin(["dome", "closed"]), -1, 0)
def pval(n, w):  # one-sided binomial, normal approx, H0 p=0.5
    z = (w - 0.5) * 2 * math.sqrt(n); return 0.5 * math.erfc(z / math.sqrt(2))
rows = []
for name, s in list(c.items()) + [("Wind 15+ mph outdoors: bet the under", sig_tot)]:
    s = pd.Series(s, index=G.index).fillna(0)
    tot = name.startswith("Wind"); line = G.total_line if tot else G.spread_line; res = G.total if tot else G.result
    r = {"rule": name}
    for lab, m in (("2012-13 (new)", G.season <= 2013), ("2014-20", G.season.between(2014, 2020)), ("2021-26", G.season >= 2021), ("all 2014-26", G.season >= 2014)):
        n, w, _ = _wins(s[m], line[m], res[m]); r[lab] = f"{w:.3f} (n={n})" if n else "no data"
        if lab == "all 2014-26": r["p"] = pval(n, w); r["n_all"] = n; r["w_all"] = w
    seas = [(_wins(s[G.season == y], line[G.season == y], res[G.season == y])) for y in range(2014, 2027)]
    r["seasons >50%"] = f"{sum(1 for n, w, _ in seas if n and w > 0.5)}/{sum(1 for n, w, _ in seas if n)}"
    if not tot:
        n, w, _ = _wins(s, G.game_id.map(_PM3), G.result); r["Polymarket T-3d"] = f"{w:.3f} (n={n})"
    r["survives 215-test correction"] = r["p"] < 0.05 / 215
    rows.append(r)
out = pd.DataFrame(rows); pd.set_option("display.width", 250); pd.set_option("display.max_colwidth", 70)
print(out.drop(columns=["n_all", "w_all"]).assign(p=lambda d: d.p.map(lambda x: f"{x:.4f}")).to_string(index=False))
out.to_csv("recheck.csv", index=False)
