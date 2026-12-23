import sys, time, logging
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
from ytsum.youtube import get_video_info
from ytsum.sources import gemini_video
from ytsum.schema import SourceError
vid = sys.argv[1]; hint = sys.argv[2] if len(sys.argv) > 2 else None
info = get_video_info(vid); t0 = time.time()
try:
    t = gemini_video.fetch(info, lang_hint=hint)
except SourceError as e:
    print("SourceError:", e.reason); sys.exit(1)
el = time.time() - t0
print(f"\n{vid} dur={info.duration_s/60:.1f}min lang={t.language} model={t.model} segments={len(t.segments)} time={el:.1f}s")
print("warnings:", t.warnings)
for u in t.usage: print("usage:", u)
n = 6
for s in t.segments[:n]: print(f"  [{s.start:7.1f}] {s.text}")
print("  ...")
for s in t.segments[-3:]: print(f"  [{s.start:7.1f}] {s.text}")
