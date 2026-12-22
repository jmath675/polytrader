"""Bluesky posts that could break NBA injury news, with exact post times -> backtest/nba_news_posts.csv.gz, plus when the league really
uploaded each official injury report -> backtest/nba_report_times.csv. Runs in the nba-news-pull workflow; input to nba_news_speed.py."""
import re, time
from concurrent.futures import ThreadPoolExecutor
import pandas as pd, requests

API, SINCE = "https://public.api.bsky.app/xrpc/", "2026-10-20"
PACKS = ["shamsbot.bsky.social/3l6bgom3nju24", "howardbeck.bsky.social/3lb6eqlytrv2u", "mikevorkunov.bsky.social/3lah53b2rvu2a", "dannyheifetz.bsky.social/3liitxtczxv2q",
         "stevem.bsky.social/3laz7frtjde2o", "davelevitan.bsky.social/3lays7le5e62s", "sbnation.bsky.social/3lmruvqcmds2i", "donyellfreak.bsky.social/3m3vippvocw2v"]
EXTRA = ["fantasynbanews.bsky.social", "shamsbot.bsky.social", "hoopsrumors.bsky.social", "underdognba.bsky.social", "rotowire.bsky.social", "nba.bankbryan.com", "howardbeck.bsky.social"]
WORDS = re.compile(r"\b(out|ruled|sits?|sitting|miss(es|ing)?|available|play(s|ing)?|start(s|ing|ers?)?|lineup|return(s|ing)?|inactive|active|questionable|doubtful|probable|upgraded|downgraded|rest(ing)?|injury|scratch(ed)?|gtd)\b", re.I)


def get(path, **p):
    for i in range(4):
        try:
            r = requests.get(API + path, params=p, timeout=30)
            if r.status_code == 429 or r.status_code >= 500: time.sleep(5 * 2 ** i); continue
            return r.json() if r.ok else {}
        except requests.RequestException: time.sleep(2 ** i)
    return {}


def members(pack):
    h, key = pack.split("/")
    did = get("com.atproto.identity.resolveHandle", handle=h).get("did")
    uri = (get("app.bsky.graph.getStarterPack", starterPack=f"at://{did}/app.bsky.graph.starterpack/{key}").get("starterPack") or {}).get("list", {}).get("uri")
    out, cur = [], None
    while uri:
        d = get("app.bsky.graph.getList", list=uri, limit=100, **({"cursor": cur} if cur else {}))
        out += [i["subject"]["handle"] for i in d.get("items", [])]; cur = d.get("cursor")
        if not cur: break
    print(pack, len(out)); return out


def posts(h):
    out, cur = [], None
    for _ in range(80):
        d = get("app.bsky.feed.getAuthorFeed", actor=h, limit=100, filter="posts_no_replies", **({"cursor": cur} if cur else {}))
        own = [f["post"] for f in d.get("feed", []) if not f.get("reason")]
        out += [(h, p["record"]["createdAt"], p["indexedAt"], re.sub(r"\s+", " ", p["record"].get("text", ""))[:300]) for p in own if p["indexedAt"] >= SINCE]
        cur = d.get("cursor")
        if not cur or own and own[-1]["indexedAt"] < SINCE: break
    return out


if __name__ == "__main__":
    names = {n.split(" ", 1)[1].lower() for n in pd.read_csv("data/nba/box_2027.csv.gz").athlete_display_name.unique() if " " in n}
    names |= {re.sub(r" (jr\.|sr\.|ii|iii|iv)$", "", n) for n in names}
    who = sorted(set(EXTRA).union(*map(members, PACKS)))
    with ThreadPoolExecutor(8) as ex: raw = [r for l in ex.map(posts, who) for r in l]
    d = pd.DataFrame(raw, columns=["who", "created", "indexed", "text"])
    has = d.text.map(lambda t: bool(WORDS.search(t)) and any(n in t.lower() for n in names))
    d[has].sort_values("indexed").to_csv("backtest/nba_news_posts.csv.gz", index=False)
    print(len(who), "accounts,", d.who.nunique(), "posted,", len(d), "posts,", has.sum(), "kept")
    ts = pd.to_datetime(pd.read_csv("data/nba/injury_changes.csv.gz").t_et.unique())
    def head(t):
        try: return t, requests.head(f"https://ak-static.cms.nba.com/referee/injury/Injury-Report_{t:%Y-%m-%d_%I_%M%p}.pdf", timeout=30, headers={"User-Agent": "Mozilla/5.0"}).headers.get("Last-Modified")
        except requests.RequestException: return t, None
    with ThreadPoolExecutor(8) as ex: h = pd.DataFrame(ex.map(head, ts), columns=["t_et", "uploaded"])
    h.to_csv("backtest/nba_report_times.csv", index=False); print(len(h), "reports,", h.uploaded.notna().sum(), "with a time")
