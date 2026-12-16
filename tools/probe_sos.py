"""One-off probe (Dec 16): can a GitHub runner read Sharp or Square YouTube transcripts and @sharporsquare_ X posts?"""
import re, requests
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36", "Accept-Language": "en-US"}
def get(u):
    try:
        r = requests.get(u, headers=UA, timeout=30); print(u, r.status_code, len(r.text)); return r.text
    except Exception as e:
        print(u, "ERR", e); return ""
vids = []
for u in ["https://www.youtube.com/@SharporSquare/videos", "https://www.youtube.com/@sharporsquarepod/videos",
          "https://www.youtube.com/results?search_query=%22sharp+or+square%22+nfl+bets"]:
    t = get(u)
    ch = re.findall(r'"channelId":"(UC[\w-]{22})"', t)[:3]; v = list(dict.fromkeys(re.findall(r'"videoId":"([\w-]{11})"', t)))[:5]
    titles = re.findall(r'"title":\{"runs":\[\{"text":"([^"]{10,90})"', t)[:5]
    print("  channels", ch, "videos", v, "titles", titles); vids += v
try:
    from youtube_transcript_api import YouTubeTranscriptApi
    for v in vids[:3]:
        try:
            tr = YouTubeTranscriptApi().fetch(v); txt = " ".join(s.text for s in tr)
            print("TRANSCRIPT OK", v, len(txt), txt[-300:])
        except Exception as e:
            print("TRANSCRIPT FAIL", v, type(e).__name__, str(e)[:200])
except ImportError as e:
    print("no youtube_transcript_api", e)
for u in ["https://syndication.twitter.com/srv/timeline-profile/screen-name/sharporsquare_", "https://x.com/sharporsquare_",
          "https://cdn.syndication.twimg.com/timeline/profile?screen_name=sharporsquare_", "https://nitter.net/sharporsquare_"]:
    t = get(u); print("  tweet-ish text:", re.findall(r'"full_text":"([^"]{20,200})"|"text":"([^"]{20,200})"', t)[:3])
