"""Sharp or Square: transcribe the latest Thursday episode (the show's 5 named bets) with local Whisper.
Writes state/podcasts/<YYYY-MM-DD>.txt (timestamped lines). Free, no API: feed + mp3 + faster-whisper."""
import datetime as dt, os, re, sys, xml.etree.ElementTree as ET
import requests

SHOW_ID = 1837415115  # Apple Podcasts id of "Sharp or Square"
OUT = os.path.join(os.path.dirname(__file__), "..", "state", "podcasts")
UA = {"User-Agent": "polytrader-sandbox/0.1"}


def episodes():
    feed = requests.get("https://itunes.apple.com/lookup", params={"id": SHOW_ID}, headers=UA, timeout=30).json()["results"][0]["feedUrl"]
    print("feed", feed)
    root = ET.fromstring(requests.get(feed, headers=UA, timeout=60).content)
    for it in root.iter("item"):
        enc = it.find("enclosure")
        when = dt.datetime.strptime(it.findtext("pubDate").strip()[:25], "%a, %d %b %Y %H:%M:%S")
        yield {"title": it.findtext("title"), "date": when, "mp3": enc.get("url") if enc is not None else None}


PICK_SHOWS = re.compile(r"^\s*(SHARP|FINAL) NFL", re.I)  # Thursday "SHARP ... Bets", Sunday "FINAL ... Bets" (official five)


def main():
    eps = list(episodes())[:20] if not (len(sys.argv) > 1) else list(episodes())
    for e in eps:
        print(e["date"].strftime("%a %Y-%m-%d %H:%M"), "|", e["title"])
    want = sys.argv[1] if len(sys.argv) > 1 else None  # optional YYYY-MM-DD; default: pick shows from the last 8 days
    cutoff = dt.datetime.utcnow() - dt.timedelta(days=8)
    pick = [e for e in eps if e["mp3"] and PICK_SHOWS.match(e["title"] or "") and
            (e["date"].strftime("%Y-%m-%d") == want if want else e["date"] >= cutoff)]
    os.makedirs(OUT, exist_ok=True)
    model = None
    for e in pick:
        path = os.path.join(OUT, e["date"].strftime("%Y-%m-%d") + ".txt")
        if os.path.exists(path):
            print("already transcribed", path); continue
        print("transcribing:", e["title"])
        with open("/tmp/ep.mp3", "wb") as f:
            f.write(requests.get(e["mp3"], headers=UA, timeout=600).content)
        if model is None:
            from faster_whisper import WhisperModel
            model = WhisperModel("base.en", device="cpu", compute_type="int8")
        import subprocess, numpy as np  # decode with the runner's ffmpeg (avoids PyAV version clashes)
        raw = subprocess.run(["ffmpeg", "-nostdin", "-i", "/tmp/ep.mp3", "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                             capture_output=True, check=True).stdout
        audio = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
        segs, _ = model.transcribe(audio, vad_filter=True)
        with open(path, "w") as f:
            f.write(f"# {e['title']}\n# published {e['date']:%Y-%m-%d %H:%M} UTC\n")
            for sg in segs:
                f.write(f"[{int(sg.start // 60):3d}:{int(sg.start % 60):02d}] {sg.text.strip()}\n")
        print("wrote", path)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--list-since"]:  # backfill: JSON list of pick-show dates since a date
        import json
        print(json.dumps(sorted({e["date"].strftime("%Y-%m-%d") for e in episodes()
                                 if e["mp3"] and PICK_SHOWS.match(e["title"] or "") and e["date"].strftime("%Y-%m-%d") >= sys.argv[2]})))
    else:
        main()
