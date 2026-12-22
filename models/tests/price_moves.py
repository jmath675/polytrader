"""Learn which early Polymarket US prices move by game time, and by how much (data/{nfl,cbb}/us_prices). Thin markets first: halves, quarters, team totals, props.
Target: closing mid price minus the mid price now. No stats and no score model go in, only prices known at the time:
  cross   what the full-game spread and total say this market should cost (relation learned from past closes), minus its price
  ladder  what the other lines of the same market say, minus its price
  move    how far it moved since the snapshot before; also book width, price level, and the full-game line's own move through `cross`
Refit every week on earlier games only. Bet when predicted move - half the book - fee >= EDGE: one bet per market (best line), first hour that qualifies.
Bar, set Dec 22 2026 before the first run: the closing mid beats ask + fee by 1c+, t >= 2 by game, both halves of the test positive, 100+ bets in 30+ games,
AND held to settlement the same bets make money. 4 main tests (2 sports x 2 learners); everything else printed is a breakdown, not a finding.
Result Dec 22: NFL trees pass, but 698 of 826 bets are on books shown exactly 1.0c wide. Live, 22 of 24 such books had a best order of 0.01 shares,
with a real $15 costing far more, so this is not a usable edge. Rerun on real books (models/nfl/real_books.py) once there are about 160 games.
NFL weeks 16+ of 2026 are left out: they are the February check.
Usage: python models/tests/price_moves.py [nfl|cbb]   (needs scikit-learn)"""
import glob, os, sys
import numpy as np, pandas as pd
from scipy.special import ndtr, ndtri
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge

FEE, EDGE, MAXBOOK = 0.0695, 1.0, 12
CFG = {"nfl": dict(hours=["72", "48", "24", "12"], prev={"72": "96", "48": "60", "24": "36", "12": "18"}, fill={"72": "60", "48": "36", "24": "18", "12": "8"}, test="09"),
       "cbb": dict(hours=["18", "12", "6", "3"], prev={"18": "21", "12": "15", "6": "9", "3": "4"}, fill={"18": "15", "12": "9", "6": "5", "3": "2"}, test="2026-12-01")}
FEATS = ["cross", "ladder", "move", "width", "level", "fresh"]
fee = lambda c: FEE * c * (100 - c) / 100


def load(lg):
    fs = sorted(glob.glob(f"data/{lg}/us_prices/*.csv.gz"))
    d = pd.concat([pd.read_csv(f).assign(game=os.path.basename(f)[:-7]) for f in fs], ignore_index=True)
    d = d[d.won.isin([0, 1])].copy()
    if lg == "nfl":
        d = d[d.game.str[5:7] <= "15"]
        d["when"] = d.game.str[5:7]                       # refit weekly
    else:
        d["game"], d["day"] = d.event, d.game
        d["when"] = pd.to_datetime(d.day).dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
        d.loc[d.day >= "2026-12-01", "when"] = d.when.clip(lower="2026-12-01")
    p = d.slug.str.split("-")
    d["away"] = p.str[2]
    d["ent"] = d.slug.str.replace(r"-(neg|pos|total)?-?\d+pt\d+$|-gte\d+$", "", regex=True)
    body = d.slug.str.replace(r"^.*?\d{4}-\d\d-\d\d", "", regex=True)
    codes = body.str.split("-")
    d["side"] = [1 if a in c else (-1 if h in c else 0) for a, h, c in zip(p.str[2], p.str[3], codes)]
    spread = d.type.str.endswith("spread")
    d["x"] = np.where(spread, -d.line, d.line)            # long side wins when the result is above x
    d["x"] = d.x.fillna(0)
    d["group"] = np.select([d.type.str.startswith(("full_game", "team_full_game")) | d.type.str.contains("moneyline"), d.type.str.startswith("player"),
                            d.type.str.contains("total_points|team_points")], ["main", "props", "team total"], "half/quarter")
    d["key"] = d.type + d.side.abs().astype(str) + np.where(d.slug.str.endswith("draw"), "draw", "")
    return d


def snap(d, h):
    """Usable books at hour h: mid price in cents and width."""
    l, s = d[f"l_{h}"], d[f"s_{h}"]
    mid, w = (l + 100 - s) / 2, l + s - 100
    return mid.where(w.between(0, MAXBOOK) & mid.between(8, 92)), w


def centre(d, mid, sd):
    """Each market's own number: median over its lines of x + sd * z(price)."""
    c = d.x + d.key.map(sd) * ndtri(mid / 100)
    return c.groupby(d.ent).transform("median"), c


def spreads(d, mid):
    """Points per z for each market type, from how price falls along its own ladder; 1 where there is no ladder."""
    z = pd.Series(ndtri(mid / 100), d.index); ok = z.notna()
    x, z, e, k = d.x[ok], z[ok], d.ent[ok], d.key[ok]
    dx, dz = x - x.groupby(e).transform("mean"), z - z.groupby(e).transform("mean")
    b = -(dx * dz).groupby(k).sum() / (dx ** 2).groupby(k).sum().replace(0, np.nan)
    return (1 / b.where(b > 0)).reindex(d.key.unique()).fillna(1.0)


def main_view(d, c):
    """Full-game margin for this market's team (or team 1) and total."""
    f = d.type.str.endswith("full_game_spread"), d.type.isin(["team_full_game_total", "full_game_total"])
    A, T = (d.game.map(c[m].groupby(d.game[m]).first()) for m in f)
    return np.column_stack([np.ones(len(d)), A * np.where(d.side == -1, -1, 1), T])


def features(d, h, train, cfg):
    """Everything learned from `train` rows only (closing prices of earlier games), then applied at hour h."""
    m0, _ = snap(d, "0"); sd = spreads(d[train], m0[train]).reindex(d.key.unique()).fillna(1.0)
    c0, _ = centre(d, m0, sd); X0 = main_view(d, c0)
    mid, w = snap(d, h); cen, own = centre(d, mid, sd); X = main_view(d, cen)
    fair, u = pd.Series(np.nan, d.index), ~d.ent.duplicated()
    for k, i in d.groupby("key").indices.items():
        if d.group.iloc[i[0]] in ("main", "props"): continue
        r = i[(train & u & c0.notna()).values[i] & np.isfinite(X0[i]).all(1)]
        if len(r) >= 30: fair.iloc[i] = X[i] @ np.linalg.lstsq(X0[r], c0.values[r], rcond=None)[0]
    s = d.key.map(sd); before, _ = snap(d, cfg["prev"][h])
    out = pd.DataFrame({"mid": mid, "width": w, "cross": 100 * ndtr((fair - d.x) / s) - mid, "ladder": 100 * ndtr((cen - d.x) / s) - mid,
                        "move": mid - before, "level": mid - 50, "y": m0 - mid}, index=d.index)
    out["fresh"] = out.move.isna().astype(float)
    out[["cross", "ladder", "move"]] = out[["cross", "ladder", "move"]].fillna(0).clip(-20, 20)
    return out[mid.notna()]


def fit_predict(kind, tr, te):
    p = pd.Series(np.nan, te.index)
    if kind == "trees":
        g = lambda q: pd.concat([q[FEATS], pd.get_dummies(q.group).reindex(columns=["half/quarter", "main", "props", "team total"], fill_value=0).astype(float)], axis=1)
        m = HistGradientBoostingRegressor(max_iter=150, learning_rate=.05, max_leaf_nodes=15, min_samples_leaf=300, l2_regularization=10, random_state=0)
        return pd.Series(m.fit(g(tr), tr.y.clip(-15, 15)).predict(g(te)), te.index)
    for k, q in te.groupby("group"):
        t = tr[tr.group == k]
        if len(t) >= 300: p[q.index] = Ridge(alpha=len(t) * .01).fit(t[FEATS], t.y.clip(-15, 15)).predict(q[FEATS])
    return p


def price(p):
    """Buy the side the model says will rise, at the displayed ask plus fee, all in cents."""
    long = p.pred > 0
    ask, ask2 = np.where(long, p.l, p.s), np.where(long, p.l2, p.s2)
    close, won, now = np.where(long, p.mid0, 100 - p.mid0), np.where(long, p.won, 1 - p.won), np.where(long, p.mid, 100 - p.mid)
    cost = ask + fee(ask)
    return p.assign(edge=p.pred.abs() - (cost - now), clv=close - cost, pnl=100 * won - cost, late=close - ask2 - fee(ask2))


def check():
    q = price(pd.DataFrame(dict(pred=[5., -5.], l=[51., 51.], s=[53., 53.], l2=[52., 52.], s2=[53., 53.], mid=[49., 49.], mid0=[56., 44.], won=[1, 1])))
    assert np.allclose(q.edge, [5 - 2 - fee(51), 5 - 2 - fee(53)]) and np.allclose(q.clv, [5 - fee(51), 3 - fee(53)]) and np.allclose(q.pnl, [49 - fee(51), -53 - fee(53)])


def choose(p):
    """One bet per market: the first hour with a line that qualifies, best line at that hour."""
    b = p[p.edge >= EDGE].sort_values(["h", "edge"], ascending=[False, False])
    return b.drop_duplicates("ent")


def stats(x, game):
    """Mean and t, clustered by game."""
    x = x.dropna(); m = x.mean(); g = (x - m).groupby(game[x.index]).sum()
    return m, m / max(np.sqrt((g ** 2).sum()) / len(x), 1e-9)


def show(name, b):
    if len(b) < 20: print(f"{name:26s} only {len(b)} bets"); return
    early = b.when <= b.when.sort_values().iloc[len(b) // 2 - 1]
    (c, ct), (s, st) = stats(b.clv, b.game), stats(b.pnl, b.game); a, z = b.clv[early].mean(), b.clv[~early].mean()
    ok = c >= 1 and ct >= 2 and min(a, z) > 0 and s > 0 and len(b) >= 100 and b.game.nunique() >= 30
    print(f"{name:26s} {len(b):5d} bets {b.game.nunique():4d} games | close beats cost {c:+5.2f}c t {ct:+5.1f} ({a:+.1f}/{z:+.1f}) | settled {s:+5.1f}c t {st:+.1f} | filled a snapshot later {b.late.mean():+5.2f}c{'  PASS' if ok else ''}")


def run(lg):
    cfg, d = CFG[lg], load(lg)
    preds = {"ridge": [], "trees": []}
    for w in sorted(d.when[d.when >= cfg["test"]].unique()):
        train = d.when < w; now = d[train | (d.when == w)]; tr_mask = now.when < w; F = []
        for h in cfg["hours"]:
            f = features(now, h, tr_mask, cfg)
            f = f.join(now[["game", "when", "ent", "group", "type", "won"]]); f["h"] = float(h)
            f["l"], f["s"] = now[f"l_{h}"], now[f"s_{h}"]
            f["l2"], f["s2"], f["mid0"] = now[f"l_{cfg['fill'][h]}"], now[f"s_{cfg['fill'][h]}"], f.mid + f.y
            F.append(f.reset_index(names="row"))
        F = pd.concat(F, ignore_index=True)
        tr, te = F[(F.when < w) & F.y.notna()], F[F.when == w]
        for k in preds: preds[k].append(te.assign(pred=fit_predict(k, tr, te)))
    for k, v in preds.items():
        p = pd.concat(v, ignore_index=True)
        p = price(p)
        thin = p[(p.group != "main")]
        exact = (p.width - 1).abs() < .05
        r = thin.dropna(subset=["y", "pred"]); print(f"\n{lg} {k}: {r.game.nunique()} test games, corr of predicted and real move {r.pred.corr(r.y):+.2f}, R2 {1 - ((r.y - r.pred) ** 2).sum() / (r.y ** 2).sum():+.3f}")
        b = choose(thin); show("MAIN TEST thin markets", b)
        for g, q in b.groupby("group"): show("  " + g, q)
        for h, q in b.groupby("h"): show(f"  {h:g}h out", q)
        show("  control: full game", choose(p[p.group == "main"]))
        show("  without exact-1c books", choose(thin[~exact[thin.index]]))
        show("  only exact-1c books", choose(thin[exact[thin.index]]))


if __name__ == "__main__":
    check()
    for lg in sys.argv[1:] or ["nfl", "cbb"]: run(lg)
