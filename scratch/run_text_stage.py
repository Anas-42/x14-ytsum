"""End-to-end test of ASR → translate → summarize WITHOUT YouTube (local audio file)."""
import sys, time, logging, json
logging.basicConfig(level=logging.WARNING)
from pathlib import Path
from ytsum.sources.audio_asr import transcribe_file
from ytsum import translate, summarize
audio, target = sys.argv[1], sys.argv[2]
t0 = time.time(); tr = transcribe_file(Path(audio), "ar", providers=["groq:whisper-large-v3"])
print(f"ASR: {len(tr.segments)} segments, lang={tr.language}, {time.time()-t0:.1f}s")
t1 = time.time(); out, tu, tw = translate.translate(tr.segments, tr.language, target)
print(f"TRANSLATE -> {target}: {time.time()-t1:.1f}s usage={[u['model'] for u in tu]} warnings={tw}")
if out:
    for o, s in list(zip(out, tr.segments))[:4]: print(f"  [{s.start:5.1f}] {s.text}\n          -> {o.text}")
t2 = time.time(); sm, su = summarize.summarize(tr.segments, target, "https://www.youtube.com/watch?v=TESTAUDIO01", title="Renewable energy (synthetic test)")
print(f"\nSUMMARY ({target}) by {sm.model} in {time.time()-t2:.1f}s, warnings={sm.warnings}")
print(sm.summary)
for p in sm.key_points: print(f"  - [{p.timestamp}] {p.point}   (lines {p.line_ids})")
print("usage:", su)
