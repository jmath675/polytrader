"""Metrics dashboard: one self-contained HTML page built from state/fills.csv, state/portfolio.json
and state/clv_signals.csv. Aggregates by Pacific-time day; the page rolls days up to weeks and months.

    python -m polytrader.dashboard [out.html] [--encrypt]      (default: dashboard/index.html)

run.yml rebuilds it about every 30 minutes and publishes it to the gh-pages branch (GitHub Pages).
With --encrypt the page is AES-GCM encrypted with a key derived from the DASHBOARD_PIN environment
variable (a GitHub Actions secret), so the published file is unreadable without the PIN. If the secret
is missing, a locked placeholder is published instead of the open page.
"""
import base64
import hashlib
import secrets
import csv
import datetime as dt
import json
import os
import re
import sys
from collections import defaultdict
from zoneinfo import ZoneInfo

from . import config as C

TZ = ZoneInfo("America/Los_Angeles")
HERE = os.path.dirname(os.path.abspath(__file__))
_day_cache = {}


def pt_day(ts):
    """'YYYY-MM-DD HH:MM' UTC -> Pacific date string. Cached per hour (the date only changes on the hour)."""
    key = ts[:13]
    d = _day_cache.get(key)
    if d is None:
        t = dt.datetime.strptime(key, "%Y-%m-%d %H").replace(tzinfo=dt.timezone.utc)
        d = _day_cache[key] = t.astimezone(TZ).strftime("%Y-%m-%d")
    return d


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def skip_reason(note):
    """Collapse per-price skip notes ('US price 0.54 above trader's 0.53') into one bucket."""
    n = (note or "").strip()
    n = re.sub(r"\d+\.\d+", "x", n)
    n = re.sub(r"\d+%", "x%", n)
    return n[:60] or "(no reason)"


def book_notes():
    """The comment block right above each book in config.py, as a short description."""
    src = open(os.path.join(HERE, "config.py")).read().splitlines()
    notes, block = {}, []
    for line in src:
        s = line.strip()
        if s.startswith("#"):
            block.append(s.lstrip("# ").strip())
            continue
        m = re.match(r'"([a-z0-9_]+)":\s*\{', s)
        if m and m.group(1) in C.BOOKS:
            notes[m.group(1)] = " ".join(block)[:400]
        if s:
            block = []
    return notes


def build():
    pf = json.load(open(os.path.join(C.STATE, "portfolio.json")))
    # per (book, day): buys, buy_usd, closes, basis, pnl, wins, fees, skips, lim_fill, lim_res
    daily = defaultdict(lambda: [0, 0.0, 0, 0.0, 0.0, 0, 0.0, 0, 0, 0])
    # per (book, trader, day): same fields as daily
    tdaily = defaultdict(lambda: [0, 0.0, 0, 0.0, 0.0, 0, 0.0, 0, 0, 0])
    skips = defaultdict(lambda: defaultdict(int))   # (book) -> reason -> n
    first = last = None
    with open(os.path.join(C.STATE, "fills.csv"), newline="") as fh:
        for f in csv.DictReader(fh):
            ts = f["time_utc"]
            if not ts:
                continue
            first = ts if first is None or ts < first else first
            last = ts if last is None or ts > last else last
            day, book, act = pt_day(ts), f["book"], f["action"]
            for d in (daily[(book, day)], tdaily[(book, f["trader"], day)]):
                note = f.get("note") or ""
                if "limit" in note:
                    d[9] += 1
                    if act == "BUY":
                        d[8] += 1
                if act == "SKIP":
                    d[7] += 1
                    continue
                fee = num(f["fee"])
                d[6] += fee
                if act == "BUY":
                    d[0] += 1; d[1] += num(f["usdc"])
                elif act in ("SELL", "SETTLE"):
                    pnl = num(f["pnl"])
                    d[2] += 1; d[3] += num(f["usdc"]) - fee - pnl   # cost (incl. buy fee) of the shares closed
                    d[4] += pnl; d[5] += 1 if pnl > 0 else 0
            if act == "SKIP":
                skips[book][skip_reason(f.get("note"))] += 1

    clv = defaultdict(lambda: [0, 0.0, 0])  # (trader, day) -> n, sum clv cents, n beat close
    p = os.path.join(C.STATE, "clv_signals.csv")
    if os.path.exists(p):
        with open(p, newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("clv_c") in (None, "") or not r.get("time_utc"):
                    continue
                if not 0.01 < num(r.get("close")) < 0.99:   # settled before the listed start: no usable close
                    continue
                c = num(r["clv_c"])
                x = clv[(r["trader"], pt_day(r["time_utc"]))]
                x[0] += 1; x[1] += c; x[2] += c > 0

    notes = book_notes()
    books = []
    for name, bk in pf["books"].items():
        cfg = C.BOOKS.get(name, {})
        pos = bk.get("positions", {})
        books.append({
            "name": name, "active": name in C.BOOKS, "live": name in getattr(C, "LIVE_BOOKS", {}),
            "why": getattr(C, "LIVE_BOOKS", {}).get(name) or getattr(C, "OUT_REASONS", {}).get(name, "Not reviewed."), "mode": cfg.get("mode", "?"), "stake": cfg.get("stake"),
            "source": cfg.get("source") or ("fixed wallets" if cfg.get("wallets") else "?"),
            "note": notes.get(name, ""), "start_cash": bk["start_cash"], "cash": round(bk["cash"], 2),
            "realized": round(bk["realized_pnl"], 2), "fees": round(bk["fees"], 2),
            "open_n": len(pos), "open_cost": round(sum(x["cost"] + x["fee"] for x in pos.values()), 2),
            "pending": len(bk.get("pending") or {}),
            "skips": sorted(skips[name].items(), key=lambda kv: -kv[1])[:6],
        })
    r2 = lambda v: round(v, 4)
    return {
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "last_cycle_utc": pf.get("last_run_utc"), "created_utc": pf.get("created_utc"),
        "first_fill_utc": first, "last_fill_utc": last, "tz": "Pacific",
        "books": books, "live_traders": sorted(getattr(C, "LIVE_TRADERS", ())),
        "daily": [[b, d] + [r2(v) for v in vals] for (b, d), vals in sorted(daily.items())],
        "traders": [[b, t, d] + [r2(v) for v in vals] for (b, t, d), vals in sorted(tdaily.items())],
        "clv": [[t, d, n, r2(s), w] for (t, d), (n, s, w) in sorted(clv.items())],
    }


PBKDF2_ITERS = 600_000

LOCK_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Polytrader metrics</title><meta name="robots" content="noindex">
<style>
:root{color-scheme:light dark}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:light-dark(#f6f6f4,#111);color:light-dark(#191919,#efefef);
font:16px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
form{background:light-dark(#fff,#191919);border:1px solid light-dark(#e4e4e0,#2e2e2e);border-radius:12px;padding:28px;width:min(340px,90vw)}
h1{font-size:20px;margin:0 0 4px}p{margin:0 0 16px;color:light-dark(#666,#9c9c9c);font-size:14px}
input[type=password]{width:100%;box-sizing:border-box;font:inherit;font-size:18px;padding:10px 12px;border-radius:8px;
border:1px solid light-dark(#ccc,#444);background:transparent;color:inherit;letter-spacing:.2em}
label{display:flex;gap:8px;align-items:center;font-size:14px;margin:12px 0}
button{width:100%;font:inherit;font-weight:600;padding:10px;border:0;border-radius:8px;background:#257de0;color:#fff;cursor:pointer;min-height:44px}
#msg{min-height:1.4em;color:#dc3c3d;font-size:14px;margin:10px 0 0}
</style></head><body>
<form id="f" autocomplete="off"><h1>Polytrader metrics</h1><p>__SUB__</p>
<input id="pin" type="password" inputmode="text" aria-label="PIN" placeholder="PIN" autofocus __DIS__>
<label><input type="checkbox" id="rem"> Remember on this device</label>
<button __DIS__>Unlock</button><div id="msg" role="status"></div></form>
<script>
const P=__PAYLOAD__;
{
const b64=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
const f=document.getElementById("f"),msg=document.getElementById("msg"),pin=document.getElementById("pin");
async function unlock(code,remember){
  const base=await crypto.subtle.importKey("raw",new TextEncoder().encode(code),"PBKDF2",false,["deriveKey"]);
  const key=await crypto.subtle.deriveKey({name:"PBKDF2",salt:b64(P.salt),iterations:P.iter,hash:"SHA-256"},base,{name:"AES-GCM",length:256},false,["decrypt"]);
  const html=new TextDecoder().decode(await crypto.subtle.decrypt({name:"AES-GCM",iv:b64(P.iv)},key,b64(P.ct)));
  if(remember){try{localStorage.setItem("polytrader_pin",code)}catch(e){}}
  document.open();document.write(html);document.close();
}
let saved=null;try{saved=localStorage.getItem("polytrader_pin")}catch(e){}
if(P&&saved){msg.style.color="inherit";msg.textContent="Unlocking…";unlock(saved).catch(()=>{try{localStorage.removeItem("polytrader_pin")}catch(e){}msg.textContent=""})}
f.addEventListener("submit",async e=>{e.preventDefault();if(!P)return;msg.style.color="inherit";msg.textContent="Unlocking…";
  try{await unlock(pin.value.trim(),document.getElementById("rem").checked);}catch(err){msg.style.color="#dc3c3d";msg.textContent="Wrong PIN.";return}
});
}
</script></body></html>"""


def encrypt_page(html, pin):
    """AES-256-GCM with a PBKDF2-SHA256 key from the PIN; the browser decrypts with Web Crypto."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, iv = secrets.token_bytes(16), secrets.token_bytes(12)
    key = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, PBKDF2_ITERS, 32)
    ct = AESGCM(key).encrypt(iv, html.encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    payload = json.dumps({"salt": b(salt), "iv": b(iv), "ct": b(ct), "iter": PBKDF2_ITERS})
    return LOCK_PAGE.replace("__SUB__", "Enter the PIN to view the dashboard.").replace("__DIS__", "").replace("__PAYLOAD__", payload)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[0] if args else os.path.join(C.ROOT, "dashboard", "index.html")
    data = build()
    tpl = open(os.path.join(HERE, "dashboard_template.html")).read()
    html = tpl.replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":")).replace("</", "<\\/"))
    if "--encrypt" in sys.argv:
        pin = os.environ.get("DASHBOARD_PIN", "").strip()
        if pin:
            html = encrypt_page(html, pin)
        else:
            print("dashboard: DASHBOARD_PIN secret is not set; publishing a locked placeholder")
            html = (LOCK_PAGE.replace("__SUB__", "Locked: the DASHBOARD_PIN secret is not set in the repo yet.")
                    .replace("__DIS__", "disabled").replace("__PAYLOAD__", "null"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w") as fh:
        fh.write(html)
    print(f"dashboard: {out} ({len(html) / 1e3:.0f} KB, {len(data['daily'])} book-days, "
          f"{len(data['traders'])} trader-days, {len(data['clv'])} clv-days)")


if __name__ == "__main__":
    main()
