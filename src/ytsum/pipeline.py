"""The manager: runs the transcript sources in order with automatic fallback, applies the
speech gate, and records exactly why each source was used, rejected or skipped.

Decision rules
  - SourceError                      → record "failed", try next source
  - unexpected exception             → record "failed (unexpected)", try next (one bad source never kills the run)
  - quality == "low" (e.g. Arabic auto-captions) → keep as backup, try next for something better
  - full-audio source finds no speech → stop with NO_SPEECH (no point paying for more sources)
  - nothing good but a backup exists → use backup, with a visible warning (graceful degradation)
  - nothing at all                   → ALL_SOURCES_FAILED with every reason
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from . import speech_gate
from .config import SOURCE_ORDER
from .schema import ErrorCode, PipelineError, SourceAttempt, SourceError, Transcript, VideoInfo
from .sources import audio_asr, captions, gemini_video

log = logging.getLogger(__name__)

# Sources that listen to the actual audio: if they find no speech, the video has none.
AUDIO_SOURCES = {"gemini_video", "audio_asr"}

SOURCES: dict[str, Callable[..., Transcript]] = {
    "captions": lambda info, hint, pref: captions.fetch(info, preferred_langs=pref),
    "gemini_video": lambda info, hint, pref: gemini_video.fetch(info, lang_hint=hint),
    "audio_asr": lambda info, hint, pref: audio_asr.fetch(info, lang_hint=hint),
}


def guess_lang_from_title(title: str | None) -> str | None:
    """Heuristic used only when YouTube has no spoken-language metadata: a title written mostly in
    Arabic script → "ar". (Assumption: product scope is AR/EN, so Persian/Urdu titles would also map
    to "ar"; English is NOT guessed from Latin script, which many languages share.)"""
    if not title:
        return None
    arabic = sum(1 for c in title if "\u0600" <= c <= "\u06FF" or "\u0750" <= c <= "\u077F")
    latin = sum(1 for c in title if c.isascii() and c.isalpha())
    return "ar" if arabic >= 3 and arabic > latin else None


def get_transcript(info: VideoInfo, target_lang: str, order: list[str] | None = None) -> tuple[Transcript, list[SourceAttempt]]:
    attempts: list[SourceAttempt] = []
    backup: Transcript | None = None
    hint = (info.default_audio_language or "").split("-")[0].lower() or None
    if hint in ("zxx", "und"):
        hint = None
    if hint is None:
        hint = guess_lang_from_title(info.title)
        if hint:
            info.warnings.append(f"YouTube has no spoken-language setting for this video; assumed '{hint}' from the title's script.")

    for name in order or SOURCE_ORDER:
        fn = SOURCES.get(name)
        if fn is None:
            attempts.append(SourceAttempt(name, "skipped", "unknown source name"))
            continue
        t0 = time.time()
        try:
            t = fn(info, hint, [target_lang])
        except SourceError as e:
            attempts.append(SourceAttempt(name, "failed", e.reason, round(time.time() - t0, 2)))
            log.info("source %s failed: %s", name, e.reason)
            continue
        except PipelineError:
            raise
        except Exception as e:  # defence in depth: a buggy source must not kill the pipeline
            log.exception("source %s crashed", name)
            attempts.append(SourceAttempt(name, "failed", f"unexpected {type(e).__name__}: {str(e)[:150]}", round(time.time() - t0, 2)))
            continue
        elapsed = round(time.time() - t0, 2)

        gate = speech_gate.check(t, info.duration_s)
        if not gate.has_speech:
            attempts.append(SourceAttempt(name, "rejected", f"no speech: {gate.reason}", elapsed))
            if name in AUDIO_SOURCES:
                raise PipelineError(
                    ErrorCode.NO_SPEECH,
                    "No usable speech was found in this video, so no summary was generated.",
                    {"source": name, "detail": gate.reason, "attempts": [a.__dict__ for a in attempts]},
                )
            continue
        t.warnings.extend(gate.warnings)

        # Language detected by the source improves hints for later sources.
        if t.language:
            hint = t.language

        if t.quality == "low":
            attempts.append(SourceAttempt(name, "rejected", "low quality (kept as backup): " + "; ".join(t.warnings[-2:]), elapsed))
            if backup is None:
                backup = t
            continue

        attempts.append(SourceAttempt(name, "ok", None, elapsed))
        return t, attempts

    if backup is not None:
        backup.warnings.append("No better source succeeded; using LOW-QUALITY transcript as last resort.")
        for a in attempts:
            if a.source.startswith("captions") and a.status == "rejected":
                a.status = "ok (fallback backup)"
        return backup, attempts

    raise PipelineError(
        ErrorCode.ALL_SOURCES_FAILED,
        "Could not obtain a transcript from any source.",
        {"attempts": [a.__dict__ for a in attempts]},
    )


# ---------------------------------------------------------------------------
# Full run: pre-flight → cache → transcript → translation → summary → cache
# ---------------------------------------------------------------------------

from dataclasses import asdict  # noqa: E402

from . import cache, cost, summarize, translate  # noqa: E402
from .config import MAX_SEGMENT_S, PIPELINE_VERSION  # noqa: E402
from .segments import split_long  # noqa: E402
from .schema import Segment  # noqa: E402
from .youtube import get_video_info, parse_video_id  # noqa: E402


def _transcript_to_dict(t: Transcript) -> dict:
    return asdict(t)


def _transcript_from_dict(d: dict) -> Transcript:
    d = dict(d)
    d["segments"] = [Segment(**s) for s in d["segments"]]
    return Transcript(**d)


def process(url: str, target_lang: str, force: bool = False, order: list[str] | None = None) -> dict:
    """Run the whole pipeline. Returns a result dict; raises PipelineError for user-facing failures."""
    if target_lang not in ("en", "ar"):
        raise PipelineError(ErrorCode.INVALID_LANGUAGE, f"Unsupported output language {target_lang!r} (use 'en' or 'ar').")
    t_start = time.time()
    timing: dict[str, float] = {}

    # A forced source order (e.g. ["audio_asr"]) disables the normal fallback chain and is cached separately.
    order = [s.strip() for s in order if s.strip()] if order else None
    if order == SOURCE_ORDER:
        order = None
    unknown = [s for s in order or [] if s not in SOURCES]
    if unknown:
        raise PipelineError(ErrorCode.CONFIG_ERROR, f"Unknown transcript source(s): {', '.join(unknown)}. Use: {', '.join(SOURCES)}.")
    variant = f"src={','.join(order)}" if order else ""

    video_id = parse_video_id(url)
    rkey = cache.result_key(video_id, target_lang, variant)
    if not force:
        hit = cache.get("results", rkey)
        if hit:
            hit["cached"] = True
            hit["timing_s"] = {**hit.get("timing_s", {}), "this_request_total": round(time.time() - t_start, 3)}
            return hit
        neg = cache.get_error(cache.error_key(video_id, variant))
        if neg:
            raise PipelineError(ErrorCode(neg["code"]), neg["message"] + " (cached result)", neg.get("details"))

    try:
        t0 = time.time()
        info = get_video_info(url)
        timing["preflight"] = round(time.time() - t0, 2)

        # Transcript (cached per video, reused across output languages)
        t0 = time.time()
        tkey = cache.transcript_key(video_id, variant)
        cached_t = None if force else cache.get("transcripts", tkey)
        if cached_t:
            transcript = _transcript_from_dict(cached_t["transcript"])
            attempts = [SourceAttempt(**a) for a in cached_t["attempts"]]
            transcript_usage: list[dict] = []  # already paid for in the original run
            transcript_cached = True
        else:
            transcript, attempts = get_transcript(info, target_lang, order)
            cache.put("transcripts", tkey, {"transcript": _transcript_to_dict(transcript), "attempts": [a.__dict__ for a in attempts]})
            transcript_usage = transcript.usage
            transcript_cached = False
        # Every line ≤ MAX_SEGMENT_S so timestamps (and key points built on them) are precise.
        transcript.segments, n_split = split_long(transcript.segments, MAX_SEGMENT_S)
        if n_split:
            transcript.warnings.append(f"Split {n_split} transcript line(s) longer than {MAX_SEGMENT_S:g} s; "
                                       "times inside those lines are estimated from text length (approximate).")
        timing["transcript"] = round(time.time() - t0, 2)

        # Translation
        t0 = time.time()
        translated, tr_usage, tr_warn = translate.translate(transcript.segments, transcript.language, target_lang)
        timing["translation"] = round(time.time() - t0, 2)

        # Summary (grounded in the original-language transcript, written in the target language)
        t0 = time.time()
        summ, sum_usage = summarize.summarize(transcript.segments, target_lang, info.url, info.title)
        timing["summary"] = round(time.time() - t0, 2)
    except PipelineError as e:
        cache.put_error(cache.error_key(video_id, variant), e.to_dict())
        raise

    timing["total"] = round(time.time() - t_start, 2)
    usages = transcript_usage + tr_usage + sum_usage
    result = {
        "pipeline_version": PIPELINE_VERSION,
        "video": asdict(info),
        "target_language": target_lang,
        "text_source": {
            "source": transcript.source,
            "model": transcript.model,
            "language": transcript.language,
            "quality": transcript.quality,
            "transcript_from_cache": transcript_cached,
            "evidence": transcript.evidence,
        },
        "source_attempts": [a.__dict__ for a in attempts],
        "source_mode": {"forced": bool(order), "order": order or list(SOURCE_ORDER)},
        "transcript": [asdict(s) for s in transcript.segments],
        "translation": None if translated is None else {"language": target_lang, "segments": [asdict(s) for s in translated]},
        "summary": summ.to_dict(),
        "warnings": info.warnings + transcript.warnings + tr_warn + summ.warnings,
        "timing_s": timing,
        "cost": cost.summarize_costs(usages),
        "usage": usages,
        "cached": False,
    }
    cache.put("results", rkey, result)
    return result
