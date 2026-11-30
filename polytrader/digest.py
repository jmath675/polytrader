"""Daily digest: write reports/YYYY-MM-DD.md and email it if Gmail secrets are set."""
import csv
import datetime as dt
import json
import os
import smtplib
from collections import Counter, defaultdict
from email.mime.text import MIMEText

from . import api, config as C

PORTFOLIO = os.path.join(C.STATE, "portfolio.json")
FILLS = os.path.join(C.STATE, "fills.csv")


def mark_to_market(positions):
    """Current value of open positions using the order book's best bid (what we could sell for)."""
    total, priced = 0.0, 0
    for p in positions.values():
        try:
            _, bids = api.book(p["token_id"])
            px = bids[0][0] if bids else 0.0
            priced += 1
        except Exception:
            px = p["cost"] / p["shares"] if p["shares"] else 0  # fall back to cost
        total += p["shares"] * px
    return total, priced


def main():
    now = dt.datetime.now(dt.timezone.utc)
    since = (now - dt.timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    pf = json.load(open(PORTFOLIO))
    fills = list(csv.DictReader(open(FILLS))) if os.path.exists(FILLS) else []
    recent = [f for f in fills if f["time_utc"] >= since]

    L = [f"# Polytrader sandbox: {now.strftime('%a %b %d, %Y')}", "",
         f"Paper money only. Sandbox started {pf.get('created_utc', '?')} UTC; last cycle {pf.get('last_run_utc', '?')} UTC.", ""]
    for bname, bk in pf["books"].items():
        mtm, _ = mark_to_market(bk["positions"])
        locked = sum(p["cost"] + p["fee"] for p in bk["positions"].values())
        equity = bk["cash"] + mtm
        ret = 100 * (equity / bk["start_cash"] - 1)
        r = [f for f in recent if f["book"] == bname]
        acts = Counter(f["action"] for f in r)
        day_pnl = sum(float(f["pnl"] or 0) for f in r if f["action"] in ("SELL", "SETTLE"))
        L += [f"## {bname}",
              f"- **Equity ${equity:,.2f}** ({ret:+.2f}% since start) = cash ${bk['cash']:,.2f} + open positions ${mtm:,.2f} at bid",
              f"- Realized P&L to date ${bk['realized_pnl']:,.2f}; fees paid ${bk['fees']:,.2f}",
              f"- Open positions: {len(bk['positions'])} (${locked:,.2f} tied up)",
              f"- Last 24h: {acts.get('BUY', 0)} buys, {acts.get('SELL', 0)} sells, {acts.get('SETTLE', 0)} settled, "
              f"{acts.get('SKIP', 0)} skipped; realized ${day_pnl:,.2f}"]
        if bk.get("pending"):
            L.append(f"- Resting limit orders: {len(bk['pending'])}")
        lim = [f for f in r if "limit" in (f.get("note") or "")]
        if lim:
            filled = sum(f["action"] == "BUY" for f in lim)
            L.append(f"- Limit orders (24h): {filled} filled / {len(lim)} resolved ({100 * filled / len(lim):.0f}% fill rate)")
        skips = Counter(f["note"] for f in r if f["action"] == "SKIP")
        if skips:
            L.append("- Skips: " + "; ".join(f"{n}× {k}" for k, n in skips.most_common(3)))
        buys = [f for f in r if f["action"] == "BUY"]
        if buys:
            us = sum(f["us_listed"] == "True" for f in buys)
            L.append(f"- Copied events also listed on Polymarket US: {us}/{len(buys)}")
        by_trader = defaultdict(float)
        for f in r:
            if f["action"] in ("SELL", "SETTLE"):
                by_trader[f["trader"]] += float(f["pnl"] or 0)
        if by_trader:
            L.append("- Realized by trader (24h): " + ", ".join(
                f"{t} ${v:,.0f}" for t, v in sorted(by_trader.items(), key=lambda kv: -kv[1])))
        if bname == "consistent" and buys:
            L += ["", "| Time (UTC) | Trader | Market | Side | Their px | Our px | $ | US |", "|---|---|---|---|---|---|---|---|"]
            for f in buys[-25:]:
                L.append(f"| {f['time_utc'][5:]} | {f['trader']} | {f['title'][:50]} | {f['outcome']} | "
                         f"{float(f['trader_price']):.2f} | {float(f['our_price']):.3f} | {float(f['usdc']):.0f} | "
                         f"{'yes' + (' @' + f['us_price'] if f['us_price'] else '') if f['us_listed'] == 'True' else 'no'} |")
        L.append("")
    wl = json.load(open(os.path.join(C.STATE, "watchlist.json"))) if os.path.exists(os.path.join(C.STATE, "watchlist.json")) else {}
    if wl:
        L += [f"Watching {len(wl.get('wallets', {}))} traders (picked {wl.get('updated_utc')} UTC): "
              + ", ".join(wl.get("wallets", {}).values()), ""]
    body = "\n".join(L)
    os.makedirs(C.REPORTS, exist_ok=True)
    path = os.path.join(C.REPORTS, f"{now.strftime('%Y-%m-%d')}.md")
    with open(path, "w") as f:
        f.write(body)
    print(body)
    if C.SMTP_USER and C.SMTP_PASS and C.DIGEST_TO:
        msg = MIMEText(body, "plain", "utf-8")
        msg["Subject"] = f"Polytrader sandbox digest {now.strftime('%b %d')}"
        msg["From"], msg["To"] = C.SMTP_USER, C.DIGEST_TO
        with smtplib.SMTP_SSL(C.SMTP_HOST, C.SMTP_PORT) as s:
            s.login(C.SMTP_USER, C.SMTP_PASS)
            s.sendmail(C.SMTP_USER, [a.strip() for a in C.DIGEST_TO.split(",")], msg.as_string())
        print("emailed", C.DIGEST_TO)
    else:
        print("(email secrets not set; report written only)")


if __name__ == "__main__":
    main()
