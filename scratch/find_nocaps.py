"""Find videos with NO caption tracks at all (official API only)."""
import os, sys, httpx
from dotenv import load_dotenv
load_dotenv(); KEY=os.environ["YOUTUBE_API_KEY"]; B="https://www.googleapis.com/youtube/v3/"
q, lang, dur, order = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
ids=[i["id"]["videoId"] for i in httpx.get(B+"search",params=dict(part="snippet",q=q,type="video",relevanceLanguage=lang,videoCaption="none",videoDuration=dur,order=order,maxResults=15,key=KEY),timeout=20).json()["items"]]
vs={v["id"]:v for v in httpx.get(B+"videos",params=dict(part="snippet,contentDetails,statistics",id=",".join(ids),key=KEY),timeout=20).json()["items"]}
for vid in ids:
    d=httpx.get(B+"captions",params=dict(part="snippet",videoId=vid,key=KEY),timeout=20).json()
    if "error" in d or d["items"]: continue
    v=vs.get(vid)
    if v: print(f"NO CAPTIONS: {vid} | {v['contentDetails']['duration']:>9} | audio={v['snippet'].get('defaultAudioLanguage')} | views={v['statistics'].get('viewCount')} | {v['snippet']['publishedAt'][:10]} | {v['snippet']['title'][:60]!r}")
