"""Step ④: is there real, usable speech? Decides BEFORE any summary is generated, so a
music-only / silent / hallucinated transcript can never produce a fabricated summary."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .schema import Transcript

MIN_WORDS = 25  # fewer real words than this → no usable speech
MIN_WORDS_PER_MIN = 5.0  # for videos > 2 min: below this density → essentially no speech
REPETITION_UNIQUE_RATIO = 0.3  # < 30 % unique lines → likely a hallucination loop

# Phrases ASR models (esp. Whisper) are known to invent on silence/music. Removed before counting.
PHANTOM_PHRASES = [
    r"thanks? (you )?for watching",
    r"please subscribe",
    r"subscribe to (my|the|our) channel",
    r"شكرا (لكم )?(على|علي) المشاهد[ةه]",
    r"اشتركوا? (في|فى) القنا[ةه]",
    r"لا تنسوا? الاشتراك",
    r"ترجمة نانسي قنقر",  # well-known Whisper Arabic hallucination from subtitle credits
    r"\[?inaudible\]?",
]
_PHANTOM = re.compile("|".join(PHANTOM_PHRASES), re.IGNORECASE)
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass
class GateResult:
    has_speech: bool
    words: int
    words_per_min: float | None
    reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def check(t: Transcript, duration_s: float | None) -> GateResult:
    texts = [_PHANTOM.sub(" ", s.text) for s in t.segments]
    words = sum(len(_WORD.findall(x)) for x in texts)
    wpm = words / (duration_s / 60) if duration_s else None
    warnings: list[str] = []

    if words < MIN_WORDS:
        return GateResult(False, words, wpm, f"Only {words} real words found (minimum {MIN_WORDS}).")
    if duration_s and duration_s > 120 and wpm is not None and wpm < MIN_WORDS_PER_MIN:
        return GateResult(False, words, wpm, f"Speech density {wpm:.1f} words/min is too low (likely music/silence).")

    lines = [x.strip().lower() for x in texts if x.strip()]
    if len(lines) > 10 and len(set(lines)) / len(lines) < REPETITION_UNIQUE_RATIO:
        warnings.append("Transcript is highly repetitive (possible ASR hallucination loop or song lyrics).")
    if wpm is not None and duration_s and duration_s > 300 and wpm < 40:
        warnings.append(f"Low speech density ({wpm:.0f} words/min): transcript may be incomplete or video mostly non-speech.")
    return GateResult(True, words, wpm, None, warnings)
