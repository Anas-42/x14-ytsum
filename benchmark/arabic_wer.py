"""Arabic transcription benchmark: WER / CER of each transcription source against HUMAN captions.

For each reference video (human Arabic captions), take a time window and transcribe it with:
  youtube_auto   — YouTube auto-generated captions (if present)
  gemini_video   — Gemini reading the YouTube URL (Try 2), same window via video offsets
  groq_whisper   — Groq whisper-large-v3 on the downloaded audio window (Try 3)
  deepgram       — Deepgram nova-3 (ar) on the same audio window
  gemini_transcribe — Google's dedicated STT model gemini-transcribe-1 on the same audio

Arabic normalisation (both sides) so orthographic conventions are not scored as recognition
errors: strip diacritics/tatweel/punctuation; أ إ آ ٱ → ا ; ة → ه ; ى → ي ; ؤ → و ; ئ → ي.

Usage: python benchmark/arabic_wer.py [--only VIDEO_ID ...] [--systems a,b,c]
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import jiwer  # noqa: E402
from youtube_transcript_api import YouTubeTranscriptApi  # noqa: E402

from ytsum import llm  # noqa: E402
from ytsum.config import youtube_proxy  # noqa: E402
from ytsum.sources import audio_asr, gemini_video  # noqa: E402
from ytsum.sources.captions import clean_text  # noqa: E402
from ytsum.youtube import get_video_info  # noqa: E402

# (video_id, window_start_s, window_end_s, note)
REFERENCES = [
    ("ZXfhxq-0fgE", 0, 347, "TED-Ed Arabic explainer (narrated, MSA)"),
    ("R78EMM01urw", 0, 668, "TEDx talk, Palestinian speaker (MSA/dialect mix)"),
    ("MOm8GWHuTbI", 0, 600, "Documentary, first 10 min (MSA narration + interviews)"),
]
OUT = ROOT / "results" / "benchmark"

_DIAC = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_PUNCT = re.compile(r"[^\w\s]|_", re.UNICODE)
_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalise_ar(text: str) -> str:
    t = clean_text(text)
    t = _DIAC.sub("", t).translate(_MAP).translate(_ARABIC_DIGITS)
    t = _PUNCT.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def window_text(segments: list[tuple[float, str]], start: float, end: float) -> str:
    return " ".join(t for s, t in segments if start <= s < end)


def captions(video_id: str, generated: bool) -> list[tuple[float, str]] | None:
    cache_file = OUT / f"{video_id}_{'auto' if generated else 'human'}_captions.json"
    if cache_file.exists():
        data = json.loads(cache_file.read_text())
        return [tuple(x) for x in data] if data is not None else None
    result = _captions_live(video_id, generated)
    cache_file.write_text(json.dumps(result, ensure_ascii=False))
    return result


def _captions_live(video_id: str, generated: bool) -> list[tuple[float, str]] | None:
    proxy = youtube_proxy()
    if proxy:
        from youtube_transcript_api.proxies import GenericProxyConfig

        api = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy))
    else:
        api = YouTubeTranscriptApi()
    listing = api.list(video_id)
    try:
        tr = listing.find_generated_transcript(["ar"]) if generated else listing.find_manually_created_transcript(["ar"])
    except Exception:
        return None
    return [(float(x["start"]), x["text"]) for x in tr.fetch().to_raw_data()]


def sys_gemini_video(info, start, end, audio):
    """Same windowing as production (5-min windows + overlap + gap refill), shifted to the benchmark window."""
    texts, usages, warns = [], [], []
    for own_s, own_e, req_s, req_e in gemini_video.make_windows(end - start):
        if req_s is None:  # short clip → single window
            own_s, own_e, req_s, req_e = 0.0, end - start, 0.0, end - start
        w = (start + own_s, start + min(own_e, end - start), start + req_s, start + min(req_e, end - start))
        segs, ws, us, *_ = gemini_video._transcribe_window_with_refill(info, w, "ar")
        texts.extend(s.text for s in segs)
        usages.extend(u.to_dict() for u in us)
        warns.extend(ws)
    return " ".join(texts), usages, warns


def sys_groq(info, start, end, audio):
    t = audio_asr.transcribe_file(audio, "ar", providers=["groq:whisper-large-v3"])
    return " ".join(s.text for s in t.segments), t.usage, t.warnings


def sys_deepgram(info, start, end, audio):
    t = audio_asr.transcribe_file(audio, "ar", providers=["deepgram:nova-3"])
    return " ".join(s.text for s in t.segments), t.usage, t.warnings


def sys_gemini_transcribe(info, start, end, audio):
    """gemini-transcribe-1 via the Interactions API (per Google's transcription docs)."""
    c = llm.client()
    f = c.files.upload(file=str(audio))
    for _ in range(30):  # wait until the uploaded file is processed
        f = c.files.get(name=f.name)
        if str(getattr(f, "state", "")).endswith("ACTIVE"):
            break
        time.sleep(2)
    resp = c.interactions.create(
        model="gemini-transcribe-1",
        input=[{"type": "audio", "uri": f.uri, "mime_type": f.mime_type}],
        generation_config={"transcription_config": {"language_codes": ["ar-EG"]}},
    )
    try:
        c.files.delete(name=f.name)
    except Exception:
        pass
    text = getattr(resp, "output_text", None) or ""
    return text, [{"provider": "google", "model": "gemini-transcribe-1", "purpose": "benchmark", "audio_seconds": end - start}], []


SYSTEMS = {
    "gemini_video": sys_gemini_video,
    "groq_whisper": sys_groq,
    "deepgram": sys_deepgram,
    "gemini_transcribe": sys_gemini_transcribe,
}


def score(ref: str, hyp: str) -> dict:
    r, h = normalise_ar(ref), normalise_ar(hyp)
    if not h:
        return {"wer": None, "cer": None, "ref_words": len(r.split()), "hyp_words": 0}
    return {"wer": round(jiwer.wer(r, h), 4), "cer": round(jiwer.cer(r, h), 4), "ref_words": len(r.split()), "hyp_words": len(h.split())}


def run_video(vid, start, end, note, systems):
    info = get_video_info(vid)
    rec = {"video": vid, "title": info.title, "note": note, "window": [start, end], "systems": {}}
    ref_caps = captions(vid, generated=False)
    if not ref_caps:
        rec["error"] = "no human Arabic captions"
        return rec
    ref = window_text(ref_caps, start, end)
    rec["reference_words"] = len(normalise_ar(ref).split())
    texts = {"reference": ref}

    auto = captions(vid, generated=True)
    if auto:
        hyp = window_text(auto, start, end)
        texts["youtube_auto"] = hyp
        rec["systems"]["youtube_auto"] = {**score(ref, hyp), "time_s": None, "cost_usd": 0.0}

    tmp = Path(tempfile.mkdtemp(prefix="ytsum_bench_"))
    try:
        audio = None
        if any(s in systems for s in ("groq_whisper", "deepgram", "gemini_transcribe")):
            src = audio_asr.download_audio(info.url, tmp)
            audio = audio_asr.cut(audio_asr.compress(src, tmp / "full.mp3"), tmp / "window.mp3", start, end)
        for name in systems:
            t0 = time.time()
            try:
                hyp, usage, warns = SYSTEMS[name](info, start, end, audio)
                from ytsum.cost import summarize_costs

                texts[name] = hyp
                rec["systems"][name] = {**score(ref, hyp), "time_s": round(time.time() - t0, 1),
                                        "cost_usd": summarize_costs(usage)["estimated_usd_at_paid_list_prices"], "warnings": warns[:3]}
            except Exception as e:
                rec["systems"][name] = {"error": f"{type(e).__name__}: {str(e)[:200]}", "time_s": round(time.time() - t0, 1)}
            print(f"   {vid} {name}: {rec['systems'][name]}", flush=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)  # never keep YouTube audio
    tf = OUT / f"{vid}_texts.json"
    old = json.loads(tf.read_text()) if tf.exists() else {}
    tf.write_text(json.dumps({**old, **texts}, ensure_ascii=False, indent=2))
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--systems", default=",".join(SYSTEMS))
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    systems = [s for s in a.systems.split(",") if s in SYSTEMS]
    for vid, start, end, note in REFERENCES:
        if a.only and vid not in a.only:
            continue
        print(f"--- {vid} [{start}-{end}s] {note}", flush=True)
        rec = run_video(vid, start, end, note, systems)
        rf = OUT / f"{vid}.json"
        if rf.exists():  # merge: keep earlier systems' scores when re-running a subset
            old = json.loads(rf.read_text())
            rec["systems"] = {**old.get("systems", {}), **rec["systems"]}
        rf.write_text(json.dumps(rec, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
