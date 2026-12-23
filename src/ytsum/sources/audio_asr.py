"""Try 3 (last resort): download the audio track and run speech recognition.

⚠ COMPLIANCE: downloading YouTube audio conflicts with the YouTube Terms of Service and
the YouTube API Developer Policies (no downloading / storing / separating audio). It is also
frequently blocked ("Sign in to confirm you're not a bot"), especially from server IPs.
This source exists for the PoC to (a) handle videos when compliant sources fail and
(b) benchmark ASR providers. Every transcript it produces carries a compliance warning,
and the audio is deleted immediately after transcription.

Pipeline: yt-dlp (audio only) → ffmpeg (mono 16 kHz 32 kbps MP3) → 10-min chunks with
overlap → per-chunk ASR with provider fallback (Groq Whisper → Deepgram) → merge.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from ..config import (
    ALLOW_AUDIO_DOWNLOAD,
    ASR_PROVIDERS,
    AUDIO_BITRATE,
    AUDIO_CHUNK_OVERLAP_S,
    AUDIO_CHUNK_S,
    MAX_SEGMENT_S,
    RETRY_ATTEMPTS,
    RETRY_BASE_DELAY_S,
    WHISPER_MAX_COMPRESSION_RATIO,
    WHISPER_MIN_AVG_LOGPROB,
    WHISPER_NO_SPEECH_PROB,
    get_key,
    youtube_proxy,
)
from ..schema import Segment, SourceError, Transcript, VideoInfo
from ..segments import words_to_lines

log = logging.getLogger(__name__)
NAME = "audio_asr"
COMPLIANCE_WARNING = (
    "Audio was downloaded from YouTube (conflicts with YouTube ToS; PoC fallback only). Audio deleted after use."
)


class ASRError(Exception):
    def __init__(self, msg: str, transient: bool = False):
        super().__init__(msg)
        self.transient = transient


# ---------- download & audio prep ----------


class _QuietLogger:
    """yt-dlp prints errors itself even with quiet=True; we report them via SourceError instead."""

    def debug(self, msg):
        pass

    def warning(self, msg):
        log.debug("yt-dlp: %s", msg)

    def error(self, msg):
        log.debug("yt-dlp: %s", msg)


def download_audio(url: str, workdir: Path) -> Path:
    import yt_dlp

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(workdir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
    }
    if youtube_proxy():
        opts["proxy"] = youtube_proxy()
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except yt_dlp.utils.DownloadError as e:
        msg = str(e)
        if "confirm you" in msg and "bot" in msg:
            raise SourceError("YouTube bot check blocked the audio download ('Sign in to confirm you're not a bot').") from e
        raise SourceError(f"Audio download failed: {msg[:160]}") from e
    files = [p for p in workdir.glob("source.*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise SourceError("Audio download produced no file.")
    return files[0]


def _ffmpeg(*args: str) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise SourceError(f"ffmpeg failed: {r.stderr.strip()[:200]}")


def probe_duration(path: Path) -> float:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True,
    )
    try:
        return float(r.stdout.strip())
    except ValueError as e:
        raise SourceError(f"Could not read audio duration: {r.stderr.strip()[:120]}") from e


def compress(src: Path, dst: Path) -> Path:
    """Mono, 16 kHz, low-bitrate MP3: what speech models need, ~14 MB per hour."""
    _ffmpeg("-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", AUDIO_BITRATE, str(dst))
    return dst


def plan_chunks(duration_s: float, chunk_s: int = AUDIO_CHUNK_S, overlap_s: int = AUDIO_CHUNK_OVERLAP_S):
    """[(own_start, own_end, cut_start, cut_end)] — same ownership idea as Gemini windows."""
    if duration_s <= chunk_s + overlap_s:
        return [(0.0, duration_s, 0.0, duration_s)]
    out, start = [], 0.0
    while start < duration_s:
        end = min(start + chunk_s, duration_s)
        out.append((start, end, max(0.0, start - overlap_s), min(duration_s, end + overlap_s)))
        start = end
    return out


def cut(src: Path, dst: Path, start: float, end: float) -> Path:
    _ffmpeg("-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(src), "-c", "copy", str(dst))
    return dst


# ---------- ASR backends (return list of (start, end, text) relative to the chunk) ----------


def filter_whisper_segments(segments: list[dict]) -> tuple[list[tuple[float, float, str]], int]:
    """Drop segments Whisper itself flags as likely non-speech or hallucinated
    (silence → 'Thanks for watching', repetition loops)."""
    kept, dropped = [], 0
    for s in segments:
        no_speech = s.get("no_speech_prob", 0.0) or 0.0
        logprob = s.get("avg_logprob", 0.0) or 0.0
        cr = s.get("compression_ratio", 0.0) or 0.0
        text = (s.get("text") or "").strip()
        if not text or (no_speech > WHISPER_NO_SPEECH_PROB and logprob < WHISPER_MIN_AVG_LOGPROB) or cr > WHISPER_MAX_COMPRESSION_RATIO:
            dropped += 1
            continue
        kept.append((float(s["start"]), float(s["end"]), text))
    return kept, dropped


def asr_groq(path: Path, model: str, lang: str | None) -> tuple[list[tuple[float, float, str]], dict, str | None, list[str]]:
    from groq import APIStatusError, Groq, RateLimitError

    key = get_key("GROQ_API_KEY")
    if not key:
        raise ASRError("GROQ_API_KEY not set")
    try:
        resp = Groq(api_key=key, max_retries=0).audio.transcriptions.create(
            file=(path.name, path.read_bytes()),
            model=model,
            response_format="verbose_json",
            language=lang or None,
            temperature=0.0,
            timestamp_granularities=["word", "segment"],
        )
    except RateLimitError as e:
        raise ASRError(f"groq rate limit: {str(e)[:120]}", transient=True) from e
    except APIStatusError as e:
        raise ASRError(f"groq HTTP {e.status_code}: {str(e)[:120]}", transient=e.status_code >= 500) from e
    except Exception as e:  # network
        raise ASRError(f"groq error: {type(e).__name__}: {str(e)[:120]}", transient=True) from e
    data = resp.model_dump() if hasattr(resp, "model_dump") else dict(resp)
    segs, dropped = filter_whisper_segments(data.get("segments") or [])
    words = [(float(w["start"]), float(w["end"]), (w.get("word") or "").strip()) for w in (data.get("words") or [])]
    if words:  # exact split of over-long Whisper segments using the words inside each one
        refined = []
        for s, e, text in segs:
            inside = [w for w in words if s - 0.05 <= w[0] < e and w[2]]
            refined += words_to_lines(inside, MAX_SEGMENT_S) if e - s > MAX_SEGMENT_S and inside else [(s, e, text)]
        segs = refined
    notes = [f"Dropped {dropped} Whisper segment(s) flagged as non-speech/hallucination."] if dropped else []
    usage = {"provider": "groq", "model": model, "audio_seconds": float(data.get("duration") or 0.0)}
    return segs, usage, (data.get("language") or None), notes


_LANG_NAMES = {"arabic": "ar", "english": "en"}
SUPPORTED_LANGS = ("ar", "en")  # product scope; used to sanity-check auto language detection


def _norm_lang(code: str | None) -> str | None:
    return _LANG_NAMES.get(code.lower(), code.lower().split("-")[0]) if code else None


def _words(segs) -> int:
    return sum(len(t.split()) for _, _, t in segs)


def asr_deepgram(path: Path, model: str, lang: str | None) -> tuple[list[tuple[float, float, str]], dict, str | None, list[str]]:
    """Deepgram with a guard against wrong auto-detection.

    Real failure (JTBWXcLXKD8, Gulf Arabic, no language set on YouTube): detect_language picked
    Swedish and returned ~10 garbage words → the speech gate reported NO_SPEECH. So when no language
    is given and Deepgram detects something outside SUPPORTED_LANGS, we re-run with each supported
    language and keep the result with the most words. Extra calls are counted in usage (honest cost).
    """
    segs, usage, detected, notes = _deepgram_call(path, model, lang)
    if lang or _norm_lang(detected) in SUPPORTED_LANGS:
        return segs, usage, detected, notes
    best = (segs, detected)
    for forced in SUPPORTED_LANGS:
        s2, u2, d2, _ = _deepgram_call(path, model, forced)
        usage["audio_seconds"] += u2["audio_seconds"]
        if _words(s2) > _words(best[0]):
            best = (s2, d2)
    notes = notes + [f"Deepgram auto-detected language '{detected}' (unsupported); re-ran as {'/'.join(SUPPORTED_LANGS)} "
                     f"and kept '{best[1]}' ({_words(best[0])} words vs {_words(segs)})."]
    return best[0], usage, best[1], notes


def _deepgram_call(path: Path, model: str, lang: str | None) -> tuple[list[tuple[float, float, str]], dict, str | None, list[str]]:
    key = get_key("DEEPGRAM_API_KEY")
    if not key:
        raise ASRError("DEEPGRAM_API_KEY not set")
    params = {"model": model, "smart_format": "true", "utterances": "true", "punctuate": "true"}
    if lang:
        params["language"] = lang
    else:
        params["detect_language"] = "true"
    try:
        r = httpx.post(
            "https://api.deepgram.com/v1/listen",
            params=params,
            headers={"Authorization": f"Token {key}", "Content-Type": "audio/mpeg"},
            content=path.read_bytes(),
            timeout=600,
        )
    except httpx.HTTPError as e:
        raise ASRError(f"deepgram network error: {type(e).__name__}", transient=True) from e
    if r.status_code != 200:
        raise ASRError(f"deepgram HTTP {r.status_code}: {r.text[:150]}", transient=r.status_code in (429, 500, 502, 503, 504))
    data = r.json()
    utts = data.get("results", {}).get("utterances") or []
    words = [(float(w["start"]), float(w["end"]), (w.get("punctuated_word") or w.get("word") or "").strip())
             for u in utts for w in (u.get("words") or [])]
    words = [w for w in words if w[2]]
    if words:  # exact: lines rebuilt from per-word timings, each ≤ MAX_SEGMENT_S
        segs = words_to_lines(words, MAX_SEGMENT_S)
    else:
        segs = merge_fragments(
            [(float(u["start"]), float(u["end"]), u["transcript"].strip()) for u in utts if u.get("transcript", "").strip()],
            max_len_s=MAX_SEGMENT_S,
        )
    ch = (data.get("results", {}).get("channels") or [{}])[0]
    detected = ch.get("detected_language") or lang
    usage = {"provider": "deepgram", "model": model, "audio_seconds": float(data.get("metadata", {}).get("duration") or 0.0)}
    return segs, usage, detected, []


def merge_fragments(segs: list[tuple[float, float, str]], max_len_s: float = MAX_SEGMENT_S, max_gap_s: float = 1.0):
    """Join tiny utterance fragments into sentence-sized segments: keep joining until the text
    ends a sentence, a pause > max_gap_s occurs, or the segment would exceed max_len_s.
    Also clamps overlapping end times (seen in Deepgram output)."""
    out: list[list] = []
    for s, e, t in segs:
        if out:
            ps, pe, pt = out[-1]
            ends_sentence = pt.rstrip().endswith((".", "?", "!", "؟", "。"))
            if not ends_sentence and s - pe <= max_gap_s and e - ps <= max_len_s:
                out[-1] = [ps, max(pe, e), f"{pt} {t}"]
                continue
        out.append([s, e, t])
    for i in range(len(out) - 1):
        out[i][1] = min(out[i][1], out[i + 1][0])
    return [tuple(x) for x in out]


BACKENDS = {"groq": asr_groq, "deepgram": asr_deepgram}


def transcribe_chunk(path: Path, lang: str | None, providers: list[str] | None = None):
    """Try each provider (with retries for transient errors). Returns (segs, usage, lang, notes, provider)."""
    errors = []
    for spec in providers or ASR_PROVIDERS:
        provider, _, model = spec.partition(":")
        fn = BACKENDS.get(provider)
        if not fn:
            errors.append(f"{spec}: unknown provider")
            continue
        for attempt in range(1, RETRY_ATTEMPTS + 1):
            try:
                segs, usage, detected, notes = fn(path, model, lang)
                return segs, usage, detected, notes, spec
            except ASRError as e:
                if e.transient and attempt < RETRY_ATTEMPTS:
                    time.sleep(RETRY_BASE_DELAY_S * 2 ** (attempt - 1))
                    continue
                errors.append(f"{spec}: {e}")
                break
    raise SourceError("All ASR providers failed: " + "; ".join(errors), retryable=True)


# ---------- the source ----------


def transcribe_file(audio: Path, lang_hint: str | None = None, workdir: Path | None = None,
                    providers: list[str] | None = None, chunk_s: int = AUDIO_CHUNK_S) -> Transcript:
    """Transcribe a local audio file (used by fetch(), the benchmark, and tests)."""
    own_tmp = workdir is None
    workdir = workdir or Path(tempfile.mkdtemp(prefix="ytsum_asr_"))
    try:
        small = compress(audio, workdir / "speech.mp3")
        duration = probe_duration(small)
        segments: list[Segment] = []
        usages, notes, langs, used = [], [], [], []
        chunks = plan_chunks(duration, chunk_s=chunk_s)
        for i, (own_s, own_e, cut_s, cut_e) in enumerate(chunks):
            piece = cut(small, workdir / f"chunk_{i:03d}.mp3", cut_s, cut_e)
            chunk_lang = lang_hint or (max(set(langs), key=langs.count) if langs and langs[0] in SUPPORTED_LANGS else None)
            segs, usage, detected, n, spec = transcribe_chunk(piece, chunk_lang, providers)
            usages.append(usage)
            notes.extend(n)
            used.append(spec)
            if detected:
                langs.append(_norm_lang(detected))
            for s, e, text in segs:
                abs_s = cut_s + s
                if own_s <= abs_s < own_e or (own_e == duration and abs_s >= own_s):
                    segments.append(Segment(start=round(abs_s, 2), end=round(cut_s + e, 2), text=text))
        if len(set(used)) > 1:
            notes.append(f"ASR provider fallback occurred across chunks: {sorted(set(used))}.")
        language = max(set(langs), key=langs.count) if langs else lang_hint
        return Transcript(
            segments=segments,
            language=language,
            source="audio_asr",
            model=",".join(sorted(set(used))),
            quality="medium",
            warnings=notes,
            usage=usages,
            evidence={
                "speech_audio_seconds": round(duration, 1),
                "chunks": len(chunks),
                "asr_providers_per_chunk": used,
                "asr_audio_seconds_billed": round(sum(u.get("audio_seconds", 0.0) for u in usages), 1),
            },
        )
    finally:
        if own_tmp:
            shutil.rmtree(workdir, ignore_errors=True)


def fetch(info: VideoInfo, lang_hint: str | None = None) -> Transcript:
    if not ALLOW_AUDIO_DOWNLOAD:
        raise SourceError("Audio download disabled (ALLOW_AUDIO_DOWNLOAD=false).")
    workdir = Path(tempfile.mkdtemp(prefix="ytsum_audio_"))
    try:
        t0 = time.time()
        audio = download_audio(info.url, workdir)
        download = {
            "downloaded_file": f"audio.{audio.suffix.lstrip('.')}",
            "downloaded_bytes": audio.stat().st_size,
            "download_seconds": round(time.time() - t0, 2),
            "downloaded_audio_seconds": round(probe_duration(audio), 1),
            "video_duration_seconds": info.duration_s,
        }
        t = transcribe_file(audio, lang_hint, workdir=workdir)
        t.evidence = {**download, **t.evidence, "audio_deleted_after_use": True}
        t.warnings.insert(0, COMPLIANCE_WARNING)
        return t
    finally:
        shutil.rmtree(workdir, ignore_errors=True)  # never keep YouTube audio
