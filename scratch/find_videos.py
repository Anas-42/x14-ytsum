"""Find candidate test videos via the official YouTube Data API search, then verify caption tracks."""
import os, sys, json
import httpx
from dotenv import load_dotenv
from youtube_transcript_api import YouTubeTranscriptApi
load_dotenv()
KEY = os.environ["YOUTUBE_API_KEY"]
q, lang, caption, duration = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]  # caption: closedCaption|none|any ; duration: short|medium|long|any
r = httpx.get("https://www.googleapis.com/youtube/v3/search", params=dict(
    part="snippet", q=q, type="video", relevanceLanguage=lang, videoCaption=caption,
    videoDuration=duration, maxResults=8, key=KEY), timeout=20)
r.raise_for_status()
ids = [i["id"]["videoId"] for i in r.json()["items"]]
v = httpx.get("https://www.googleapis.com/youtube/v3/videos", params=dict(
    part="snippet,contentDetails", id=",".join(ids), key=KEY), timeout=20).json()["items"]
api = YouTubeTranscriptApi()
for it in v:
    vid = it["id"]
    try:
        tracks = [f"{t.language_code}{'(auto)' if t.is_generated else '(MANUAL)'}" for t in api.list(vid)]
    except Exception as e:
        tracks = [f"ERR:{type(e).__name__}"]
    print(f"{vid} | {it['contentDetails']['duration']:>10} | audio={it['snippet'].get('defaultAudioLanguage')} | {it['snippet']['title'][:55]!r} | {' '.join(tracks[:8])}")
