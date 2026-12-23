import sys, time, logging
logging.basicConfig(level=logging.WARNING)
from ytsum.youtube import get_video_info
from ytsum.sources import gemini_video
vid = sys.argv[1]; info = get_video_info(vid)
for run in (1, 2):
    t0 = time.time(); t = gemini_video.fetch(info, lang_hint=sys.argv[2] if len(sys.argv) > 2 else None)
    starts = [round(s.start) for s in t.segments]
    gaps = [(a, b) for a, b in zip(starts, starts[1:]) if b - a > 30]
    words = sum(len(s.text.split()) for s in t.segments)
    inp = sum(u["input_tokens"] for u in t.usage); out = sum(u["output_tokens"] for u in t.usage)
    print(f"run {run}: {time.time()-t0:.1f}s calls={len(t.usage)} segments={len(t.segments)} words={words} ({words/(info.duration_s/60):.0f} w/min) last={starts[-1]}s gaps>30s={gaps} in_tok={inp} out_tok={out}")
    for w in t.warnings: print("   warning:", w)
