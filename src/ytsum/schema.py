"""Shared data shapes used by every part of the pipeline.

Plain dataclasses (no framework) so every stage speaks the same language and
results serialise cleanly to JSON for the cache and reports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class ErrorCode(str, Enum):
    """Stable, machine-readable error codes. The user always gets one of these
    instead of a stack trace — and never a fabricated summary."""

    INVALID_URL = "INVALID_URL"
    INVALID_LANGUAGE = "INVALID_LANGUAGE"
    VIDEO_UNAVAILABLE = "VIDEO_UNAVAILABLE"  # private, removed or non-existent (API cannot tell which)
    LIVE_NOT_SUPPORTED = "LIVE_NOT_SUPPORTED"  # live now or upcoming premiere
    VIDEO_TOO_LONG = "VIDEO_TOO_LONG"  # exceeds MAX_VIDEO_DURATION_S (cost/abuse guard)
    NO_SPEECH = "NO_SPEECH"  # music-only / silent / no usable speech
    ALL_SOURCES_FAILED = "ALL_SOURCES_FAILED"  # every transcript source failed
    SUMMARY_FAILED = "SUMMARY_FAILED"  # LLM output failed validation after retry
    CONFIG_ERROR = "CONFIG_ERROR"  # missing API key etc.


class SourceError(Exception):
    """A transcript source could not produce a usable transcript. Internal: the pipeline
    catches it and moves to the next fallback, recording `reason`."""

    def __init__(self, reason: str, retryable: bool = False):
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


class PipelineError(Exception):
    """An expected, user-facing failure with a clear code and message."""

    def __init__(self, code: ErrorCode, message: str, details: dict | None = None):
        super().__init__(f"{code.value}: {message}")
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"code": self.code.value, "message": self.message, "details": self.details}


@dataclass
class Segment:
    """One line of transcript. Times are seconds from the start of the video."""

    start: float
    end: float
    text: str


@dataclass
class VideoInfo:
    """Facts about the video, gathered before any processing (the "pre-flight" check)."""

    video_id: str
    url: str
    title: str | None = None
    channel: str | None = None
    duration_s: float | None = None  # None if unknown (e.g. no-key fallback check)
    privacy: str | None = None  # public / unlisted
    live_status: str | None = None  # none / live / upcoming
    has_captions: bool | None = None  # YouTube's flag for *manual* captions
    default_audio_language: str | None = None
    age_restricted: bool = False
    info_source: str = "youtube_data_api"  # or "oembed_fallback"
    warnings: list[str] = field(default_factory=list)


@dataclass
class Transcript:
    """A timestamped transcript plus where it came from (needed for transparency + routing)."""

    segments: list[Segment]
    language: str | None  # language code of the text, e.g. "ar", "en"
    source: str  # e.g. "captions_manual", "captions_auto", "gemini_video", "audio_asr:<model>"
    model: str | None = None
    quality: str = "high"  # "high" | "medium" | "low" — low triggers escalation to the next source
    warnings: list[str] = field(default_factory=list)
    usage: list[dict] = field(default_factory=list)  # token/audio usage per API call, for cost
    evidence: dict = field(default_factory=dict)  # proof of what the source actually did (e.g. audio downloaded)

    @property
    def text(self) -> str:
        return " ".join(s.text for s in self.segments)


@dataclass
class SourceAttempt:
    """Record of one fallback step: proves fallbacks fire automatically, and why."""

    source: str
    status: str  # "ok" | "failed" | "skipped" | "rejected"
    reason: str | None = None
    elapsed_s: float = 0.0
