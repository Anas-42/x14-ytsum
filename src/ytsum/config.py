"""Central configuration: API keys (from the environment, never hard-coded) and tunables.

Keys are read from environment variables, loaded from a local `.env` file that is
git-ignored. See `.env.example`.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

HTTP_TIMEOUT_S = 15.0


def _int_env(name: str, default: int) -> int:
    """Integer from env; empty/unset → default (so a copied .env.example never crashes)."""
    v = os.environ.get(name, "").strip()
    return int(v) if v else default


# Reject absurdly long inputs (e.g. multi-year 24/7 stream archives). Cost + abuse guard.
MAX_VIDEO_DURATION_S = _int_env("MAX_VIDEO_DURATION_S", 4 * 3600)


def get_key(name: str) -> str | None:
    """Return an API key from the environment, or None if unset/empty."""
    value = os.environ.get(name, "").strip()
    return value or None


# Languages whose YouTube *auto-generated* captions we treat as low confidence
# (escalate to a better source, keep captions only as a last-resort backup).
LOW_CONFIDENCE_AUTO_CAPTION_LANGS = {"ar"}

# ---- Gemini ----
GEMINI_API_VERSION = "v1beta"
# Try 2 (YouTube URL → transcript). Ordered by measured timestamp accuracy + availability
# (docs/EXPERIMENTS.md). Each model has its own free-tier daily quota (20 req/day), so the
# list doubles as free-tier capacity. gemini-3.5-flash-lite excluded: 18 s / +3-4 s drift.
GEMINI_TRANSCRIBE_MODELS = [
    m.strip() for m in os.environ.get(
        "GEMINI_TRANSCRIBE_MODELS", "gemini-3-flash-preview,gemini-3.6-flash,gemini-3.8-flash,gemini-3.7-flash,gemini-3.5-flash"
    ).split(",") if m.strip()
]
GEMINI_VIDEO_FPS = 0.1  # we only need audio; fewer frames = ~65% fewer tokens (experiment C)
# Windows of 5 min: with 15-min windows Gemini silently stopped transcribing mid-window
# (9 min skipped on 9hz6WiWEBA4). Smaller windows cost ~the same (same audio tokens).
WINDOW_S = 5 * 60  # long videos are split into windows of this length...
WINDOW_OVERLAP_S = 15  # ...overlapping slightly so boundary sentences aren't cut
MAX_PARALLEL_WINDOWS = _int_env("MAX_PARALLEL_WINDOWS", 3)  # 3 = gentle on free tier; raise on paid tier
GAP_REFILL_S = 45  # a silence longer than this inside a window triggers one re-transcription of the gap
RETRY_ATTEMPTS = 3  # per model, for transient errors (429/500/503)
RETRY_BASE_DELAY_S = 2.0  # exponential backoff: 2 s, 4 s, 8 s
RATE_LIMIT_RETRY_DELAY_S = 20.0  # 429 without a server hint: wait this long (×attempt)
MAX_SERVER_RETRY_DELAY_S = 65.0  # honour server "retry after" hints up to this
# Client-side pacing so we stay under the free-tier per-minute limit instead of hitting 429s.
GEMINI_MAX_RPM = _int_env("GEMINI_MAX_RPM", 10)

# ---- Try 3: audio download + speech recognition ----
# ⚠ Downloading YouTube audio conflicts with YouTube ToS / Developer Policies. PoC-only fallback,
# clearly labelled in every result. Set ALLOW_AUDIO_DOWNLOAD=false to disable entirely.
ALLOW_AUDIO_DOWNLOAD = os.environ.get("ALLOW_AUDIO_DOWNLOAD", "true").lower() == "true"
# Ordered ASR backends (provider:model). Each chunk tries them in order.
# Order chosen from our Arabic benchmark (docs/PROVIDERS.md §3): Deepgram WER 0.31 vs Whisper 0.44.
ASR_PROVIDERS = [
    p.strip() for p in os.environ.get("ASR_PROVIDERS", "deepgram:nova-3,groq:whisper-large-v3").split(",") if p.strip()
]
AUDIO_CHUNK_S = 10 * 60  # 10-min chunks: 32 kbps mono MP3 ≈ 2.4 MB each (Groq free limit 25 MB)
AUDIO_CHUNK_OVERLAP_S = 5
AUDIO_BITRATE = "32k"  # speech-quality mono 16 kHz
# Whisper hallucination filters (applied to verbose_json segments)
WHISPER_NO_SPEECH_PROB = 0.6
WHISPER_MIN_AVG_LOGPROB = -1.0
WHISPER_MAX_COMPRESSION_RATIO = 2.4

# ---- Pipeline ----
# Fallback order of transcript sources. Change via env, e.g. SOURCE_ORDER=captions,audio_asr
# to run without Gemini.
SOURCE_ORDER = [
    s.strip() for s in os.environ.get("SOURCE_ORDER", "captions,gemini_video,audio_asr").split(",") if s.strip()
]

# ---- Text tasks (translation, summary): provider:model, tried in order ----
# Different models from transcription → separate free-tier quotas; Groq as non-Google fallback.
TEXT_LLM_MODELS = [
    m.strip() for m in os.environ.get(
        "TEXT_LLM_MODELS",
        "gemini:gemini-3.6-flash,gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,groq:openai/gpt-oss-120b",
    ).split(",") if m.strip()
]
TRANSLATE_BATCH_CHARS = 6000  # source characters per translation request
SUMMARY_MIN_POINTS, SUMMARY_MAX_POINTS = 4, 8

# ---- Cache ----
PIPELINE_VERSION = "1"  # bump when prompts/logic change → old cached results are ignored
# Bump to invalidate cached *results* only (translation + summary) while reusing cached transcripts.
# "2": transcript lines capped at MAX_SEGMENT_S (old results had up to 57 s lines → imprecise timestamps).
RESULT_REVISION = "2"
# Longest allowed transcript line, in seconds. Shorter lines = more precise timestamps/key points.
MAX_SEGMENT_S = float(os.environ.get("MAX_SEGMENT_S", "10"))
CACHE_PATH = os.environ.get("YTSUM_CACHE_PATH", os.path.join(os.path.dirname(__file__), "..", "..", "data", "cache.sqlite"))
# Negative cache: remember definitive failures briefly so repeated requests don't hit YouTube again.
NEGATIVE_CACHE_TTL_S = {"VIDEO_UNAVAILABLE": 3600, "LIVE_NOT_SUPPORTED": 600, "VIDEO_TOO_LONG": 86400, "NO_SPEECH": 86400}

# Optional proxy for YouTube-only traffic (captions endpoint + yt-dlp). Never used for AI APIs.
# Residential proxies are the common production workaround for YouTube IP blocking.
def youtube_proxy() -> str | None:
    return get_key("YOUTUBE_PROXY")
