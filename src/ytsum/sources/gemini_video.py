"""Try 2: Gemini transcribes directly from the public YouTube URL (no download).

Why: compliant (Google fetches the video itself), not affected by IP blocks on our side,
works for videos without captions. Free while the feature is in preview.

Long videos are split into overlapping time windows (`video_metadata` start/end offsets,
verified to work on YouTube URLs in experiment C) and transcribed in parallel.
Timestamps produced by an LLM are *generated*, not aligned, so we validate them:
out-of-window times are dropped and relative times are shifted to absolute.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

from google.genai import types

from .. import llm
from ..config import (
    GAP_REFILL_S,
    GEMINI_TRANSCRIBE_MODELS,
    GEMINI_VIDEO_FPS,
    MAX_PARALLEL_WINDOWS,
    WINDOW_OVERLAP_S,
    WINDOW_S,
)
from ..schema import Segment, SourceError, Transcript, VideoInfo

log = logging.getLogger(__name__)
NAME = "gemini_video"

SCHEMA = {
    "type": "object",
    "properties": {
        "language": {"type": "string", "description": "ISO 639-1 code of the main spoken language, e.g. 'ar', 'en'."},
        "has_speech": {"type": "boolean"},
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start": {"type": "string", "description": "Start time H:MM:SS, absolute from video start."},
                    "text": {"type": "string"},
                },
                "required": ["start", "text"],
            },
        },
    },
    "required": ["language", "has_speech", "segments"],
}

PROMPT = """You are a professional transcriber. Transcribe the SPOKEN WORDS in this video segment
{window_desc}.

Rules:
- Write exactly what is said, in the ORIGINAL spoken language. Do NOT translate.
- For Arabic, write in Arabic script exactly as spoken (keep dialect words; do not convert to Modern Standard Arabic).
- One segment per sentence or short phrase (roughly 5-15 seconds each).
- "start" = when the phrase begins, as H:MM:SS measured from the START OF THE WHOLE VIDEO (not from the segment).
- Do NOT describe music, sounds or visuals. Do NOT summarise. Do NOT invent words you cannot hear;
  write [inaudible] for unclear speech.
- If there is no speech at all, return has_speech=false and an empty segments list.{lang_hint}"""


# ---------- pure helpers (unit-tested) ----------


def make_windows(duration_s: float | None, window_s: int = WINDOW_S, overlap_s: int = WINDOW_OVERLAP_S):
    """Split [0, duration) into windows. Each window = (own_start, own_end, req_start, req_end):
    it *owns* [own_start, own_end) but requests a slightly longer span to avoid cutting sentences.
    Unknown duration → single unbounded window."""
    if not duration_s or duration_s <= window_s + overlap_s:
        return [(0.0, float("inf"), None, None)]
    windows, start = [], 0.0
    while start < duration_s:
        end = min(start + window_s, duration_s)
        windows.append((start, end, max(0.0, start - overlap_s), min(duration_s, end + overlap_s)))
        start = end
    return windows


_TS = re.compile(r"^\s*(?:(\d+):)?(\d{1,3}):(\d{1,2}(?:\.\d+)?)\s*$")


def parse_timestamp(value) -> float | None:
    """'1:02:03' / '62:03' / '02:03' / '123.5' / 123 → seconds. None if unparseable."""
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value or "").strip().strip("[]")
    m = _TS.match(s)
    if m:
        h, mi, sec = m.groups()
        return int(h or 0) * 3600 + int(mi) * 60 + float(sec)
    try:
        return float(s)
    except ValueError:
        return None


def normalise_window(raw_segments: list[dict], own_start: float, own_end: float, req_start, req_end) -> tuple[list[Segment], list[str]]:
    """Parse times, convert relative→absolute if needed, keep only segments this window owns."""
    warnings: list[str] = []
    items = []
    for r in raw_segments:
        t = parse_timestamp(r.get("start"))
        text = (r.get("text") or "").strip()
        if t is None or not text:
            continue
        items.append((t, text))
    if not items:
        return [], warnings
    # Detect relative timestamps: window starts well after 0 but all times are before it.
    if req_start and req_start > 30 and max(t for t, _ in items) < req_start - 5:
        items = [(t + req_start, x) for t, x in items]
        warnings.append(f"Window @{int(req_start)}s returned relative timestamps; shifted to absolute.")
    lo = (req_start or 0.0) - 30
    hi = (req_end if req_end is not None else float("inf")) + 30
    dropped = sum(1 for t, _ in items if not (lo <= t <= hi))
    if dropped:
        warnings.append(f"Window @{int(req_start or 0)}s: dropped {dropped} segment(s) with out-of-range timestamps.")
    items = sorted((t, x) for t, x in items if lo <= t <= hi)
    owned = [(t, x) for t, x in items if own_start <= t < own_end]
    segs = [Segment(start=t, end=t, text=x) for t, x in owned]
    return segs, warnings


def find_gaps(segs: list[Segment], own_start: float, own_end: float, min_gap: float = GAP_REFILL_S) -> list[tuple[float, float]]:
    """Spans inside the owned range with no transcribed speech longer than min_gap.
    LLMs sometimes silently stop transcribing mid-input; this is how we notice."""
    starts = [s.start for s in segs]
    points = [own_start] + starts + [own_end]
    gaps = []
    for a, b in zip(points, points[1:]):
        # after a segment, allow ~10 s for the segment itself before counting silence
        gap_start = a + (10.0 if a in starts else 0.0)
        if b - gap_start > min_gap:
            gaps.append((gap_start, b))
    return gaps


def merge_windows(per_window: list[list[Segment]], duration_s: float | None) -> list[Segment]:
    """Concatenate windows, drop boundary duplicates, and derive end times from next start."""
    out: list[Segment] = []
    for segs in per_window:
        for s in segs:
            if out and _is_duplicate(out[-1].text, s.text) and s.start - out[-1].start < WINDOW_OVERLAP_S * 2:
                continue
            out.append(s)
    for i, s in enumerate(out):
        nxt = out[i + 1].start if i + 1 < len(out) else (duration_s or s.start + 5.0)
        s.end = max(s.start, min(nxt, s.start + 30.0))
    return out


def _norm(t: str) -> str:
    return re.sub(r"[^\w]+", " ", t).strip().lower()


def _is_duplicate(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    return bool(na and nb) and (na == nb or (len(nb) > 10 and nb in na) or (len(na) > 10 and na in nb))


# ---------- the source ----------


def _transcribe_window_with_refill(info: VideoInfo, window, lang_hint: str | None):
    """Transcribe a window, then re-transcribe any suspicious silent gap once."""
    segs, warns, usages, lang, has_speech = _transcribe_window(info, window, lang_hint)
    own_start, own_end, _, _ = window
    if own_end == float("inf"):
        own_end = info.duration_s or (segs[-1].start + 10 if segs else 0)
    if not segs:
        return segs, warns, usages, lang, has_speech  # whole window silent: speech gate decides
    for g_start, g_end in find_gaps(segs, own_start, own_end):
        sub = (g_start, g_end, max(0.0, g_start - 5), g_end + 5)
        try:
            more, w2, u2, _, _ = _transcribe_window(info, sub, lang_hint)
        except llm.AllModelsFailed:
            warns.append(f"Gap {_fmt(g_start)}-{_fmt(g_end)} could not be re-transcribed.")
            continue
        usages.extend(u2)
        warns.extend(w2)
        if more:
            segs = sorted(segs + more, key=lambda s: s.start)
            warns.append(f"Recovered {len(more)} segment(s) in skipped gap {_fmt(g_start)}-{_fmt(g_end)}.")
        else:
            warns.append(f"No speech found in gap {_fmt(g_start)}-{_fmt(g_end)} (likely silence/music).")
    return segs, warns, usages, lang, has_speech


def _transcribe_window(info: VideoInfo, window, lang_hint: str | None):
    own_start, own_end, req_start, req_end = window
    if req_start is None:
        window_desc, vm = "(the whole video)", types.VideoMetadata(fps=GEMINI_VIDEO_FPS)
    else:
        window_desc = f"from {_fmt(req_start)} to {_fmt(req_end)}"
        vm = types.VideoMetadata(start_offset=f"{int(req_start)}s", end_offset=f"{int(req_end)}s", fps=GEMINI_VIDEO_FPS)
    hint = f"\n- The video is expected to be mainly in language '{lang_hint}', but transcribe whatever is actually spoken." if lang_hint else ""
    contents = types.Content(
        role="user",
        parts=[
            types.Part(file_data=types.FileData(file_uri=info.url), video_metadata=vm),
            types.Part(text=PROMPT.format(window_desc=window_desc, lang_hint=hint)),
        ],
    )
    data, usage = llm.generate_json(
        GEMINI_TRANSCRIBE_MODELS,
        contents,
        SCHEMA,
        purpose="transcribe_video",
        thinking=types.ThinkingLevel.MINIMAL,
        extra_config={"media_resolution": types.MediaResolution.MEDIA_RESOLUTION_LOW},
    )
    segs, warns = normalise_window(data.get("segments") or [], own_start, own_end, req_start, req_end)
    return segs, warns, [usage], data.get("language"), bool(data.get("has_speech", bool(segs)))


def _fmt(s: float) -> str:
    s = int(s)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


def fetch(info: VideoInfo, lang_hint: str | None = None) -> Transcript:
    if info.privacy == "unlisted":
        raise SourceError("Gemini YouTube input supports public videos only (video is unlisted).")
    windows = make_windows(info.duration_s)
    warnings: list[str] = []
    if info.duration_s is None:
        warnings.append("Duration unknown: transcribed as a single window (long videos may be truncated).")
    log.info("Gemini transcription: %d window(s)", len(windows))

    try:
        with ThreadPoolExecutor(max_workers=MAX_PARALLEL_WINDOWS) as pool:
            results = list(pool.map(lambda w: _transcribe_window_with_refill(info, w, lang_hint), windows))
    except llm.AllModelsFailed as e:
        raise SourceError(f"Gemini transcription failed on all models: {e}", retryable=True) from e

    per_window, usages, langs = [], [], []
    for segs, warns, usage_list, lang, _ in results:
        per_window.append(segs)
        warnings.extend(warns)
        usages.extend(u.to_dict() for u in usage_list)
        if lang:
            langs.append(lang.lower().split("-")[0])
    segments = merge_windows(per_window, info.duration_s)
    if not segments:
        # No speech detected: let the pipeline's speech gate decide (returns empty transcript).
        warnings.append("Gemini reported no speech.")
    language = max(set(langs), key=langs.count) if langs else lang_hint
    models_used = sorted({u["model"] for u in usages})
    return Transcript(
        segments=segments,
        language=language,
        source="gemini_video",
        model=",".join(models_used),
        quality="medium",  # generated timestamps; accuracy measured in the benchmark
        warnings=warnings,
        usage=usages,
    )
