"""Find candidate test videos using ONLY official YouTube Data API (search + videos + captions.list)."""
import os, sys
import httpx
from dotenv import load_dotenv
load_dotenv()
KEY = os.environ["YOUTUBE_API_KEY"]
B = "https://www.googleapis.com/youtube/v3/"

def tracks(vid):
    d = httpx.get(B + "captions", params=dict(part="snippet", videoId=vid, key=KEY), timeout=20).json()
    if "error" in d: return "ERR"
    return " ".join(f"{i['snippet']['language']}:{'MAN' if i['snippet']['trackKind']=='standard' else i['snippet']['trackKind']}" for i in d["items"]) or "NONE"

q, lang, caption, duration, n = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5])
ids = [i["id"]["videoId"] for i in httpx.get(B + "search", params=dict(part="snippet", q=q, type="video",
       relevanceLanguage=lang, videoCaption=caption, videoDuration=duration, maxResults=n, key=KEY), timeout=20).json()["items"]]
for it in httpx.get(B + "videos", params=dict(part="snippet,contentDetails,statistics", id=",".join(ids), key=KEY), timeout=20).json()["items"]:
    print(f"{it['id']} | {it['contentDetails']['duration']:>10} | audio={it['snippet'].get('defaultAudioLanguage')} | views={int(it['statistics'].get('viewCount',0)):>9} | {it['snippet']['title'][:50]!r} | {tracks(it['id'])}")
