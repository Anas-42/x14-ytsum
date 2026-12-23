import sys, time, logging
logging.basicConfig(level=logging.WARNING)
from ytsum.youtube import get_video_info
from ytsum import pipeline
from ytsum.schema import PipelineError
order = sys.argv[2].split(",") if len(sys.argv) > 2 else None
vid = sys.argv[1]; t0 = time.time()
try:
    info = get_video_info(vid)
    t, attempts = pipeline.get_transcript(info, "en", order)
    print(f"{vid}: USED {t.source} lang={t.language} quality={t.quality} segments={len(t.segments)} ({time.time()-t0:.1f}s)")
    for a in attempts: print(f"   {a.source:13} {a.status:22} {a.reason or ''}"[:200])
    print("   warnings:", [w[:90] for w in t.warnings])
except PipelineError as e:
    print(f"{vid}: ERROR {e.code.value}: {e.message}")
    for a in e.details.get("attempts", []): print(f"   {a['source']:13} {a['status']:10} {(a['reason'] or '')[:150]}")
