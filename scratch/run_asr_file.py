import sys, time
from pathlib import Path
from ytsum.sources.audio_asr import transcribe_file
path, provider = sys.argv[1], sys.argv[2]
lang = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] != "-" else None
chunk = int(sys.argv[4]) if len(sys.argv) > 4 else 600
t0 = time.time()
t = transcribe_file(Path(path), lang, providers=[provider], chunk_s=chunk)
print(f"{provider} lang={t.language} segments={len(t.segments)} time={time.time()-t0:.1f}s usage={t.usage}")
print("warnings:", t.warnings)
for s in t.segments: print(f"  [{s.start:6.2f}-{s.end:6.2f}] {s.text}")
