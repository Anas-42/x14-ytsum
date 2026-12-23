"""Experiment A: can we list/fetch YouTube captions from this machine?"""
import sys, time
from youtube_transcript_api import YouTubeTranscriptApi

vid = sys.argv[1]
api = YouTubeTranscriptApi()
t0 = time.time()
tl = api.list(vid)
for t in tl:
    print(f"  track: {t.language_code:6} generated={t.is_generated} translatable={t.is_translatable}")
fetched = api.fetch(vid, languages=[t.language_code for t in tl][:1])
segs = fetched.to_raw_data()
print(f"  segments={len(segs)} first={segs[0]} last_start={segs[-1]['start']:.1f}s  time={time.time()-t0:.2f}s")
