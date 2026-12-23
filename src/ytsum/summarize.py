"""Step ⑥–⑦: grounded summary with timestamps.

Hallucination controls:
  1. The model sees the transcript as numbered lines and must CITE line ids for every key point.
  2. The model never writes timestamps — our code maps cited ids → real start times.
  3. Output is schema-constrained JSON; invalid ids are dropped; 4–8 points enforced with one
     corrective retry; otherwise a clear SUMMARY_FAILED error (never a made-up summary).
  4. The prompt forbids outside knowledge and requires saying so if content is insufficient.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import llm
from .config import SUMMARY_MAX_POINTS, SUMMARY_MIN_POINTS, TEXT_LLM_MODELS
from .schema import ErrorCode, PipelineError, Segment
from .sources.captions import arabic_ratio

LANG_NAMES = {"en": "English", "ar": "Arabic (Modern Standard Arabic)"}

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "One short paragraph (3-5 sentences)."},
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "point": {"type": "string"},
                    "line_ids": {"type": "array", "items": {"type": "integer"}, "description": "1-3 transcript line ids that support this point."},
                },
                "required": ["point", "line_ids"],
            },
        },
        "enough_content": {"type": "boolean"},
    },
    "required": ["summary", "key_points", "enough_content"],
}

SYSTEM = """You summarise video transcripts. You must be strictly faithful to the transcript.
Rules:
- Use ONLY information stated in the transcript. No outside knowledge, no assumptions, no opinions.
- Write the summary and key points in {lang}, even if the transcript is in another language.
- summary: one short paragraph (3-5 sentences) covering the main topic and conclusions.
- key_points: {min_p} to {max_p} distinct points in chronological order. Each point must cite 1-3 line ids
  (the numbers in square brackets) where it is actually said. Never cite an id that does not exist.
- Do NOT write timestamps yourself.
- If the transcript is too short or unclear to summarise reliably, set enough_content=false and say so in the summary.
- Transcripts may contain recognition errors; do not invent content to fill gaps."""


@dataclass
class KeyPoint:
    point: str
    start: float
    timestamp: str
    url: str
    line_ids: list[int]


@dataclass
class Summary:
    language: str
    summary: str
    key_points: list[KeyPoint]
    model: str
    warnings: list[str]

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def fmt_ts(seconds: float) -> str:
    s = int(seconds)
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def numbered_transcript(segments: list[Segment]) -> str:
    return "\n".join(f"[{i}] ({fmt_ts(s.start)}) {s.text}" for i, s in enumerate(segments))


def validate(data: dict, segments: list[Segment], video_url: str) -> tuple[str, list[KeyPoint], list[str]]:
    """Map cited ids → timestamps, drop ungrounded points, dedupe, sort chronologically."""
    warnings: list[str] = []
    n = len(segments)
    points: list[KeyPoint] = []
    seen: set[str] = set()
    for kp in data.get("key_points") or []:
        text = (kp.get("point") or "").strip()
        ids = sorted({i for i in (kp.get("line_ids") or []) if isinstance(i, int) and 0 <= i < n})
        bad = [i for i in (kp.get("line_ids") or []) if not (isinstance(i, int) and 0 <= i < n)]
        if bad:
            warnings.append(f"Dropped invalid line id(s) {bad[:5]} cited by the model.")
        if not text or not ids:
            warnings.append(f"Dropped key point without valid supporting lines: {text[:60]!r}")
            continue
        key = text.lower()
        if key in seen:
            continue
        seen.add(key)
        start = segments[ids[0]].start
        sep = "&" if "?" in video_url else "?"
        points.append(KeyPoint(text, start, fmt_ts(start), f"{video_url}{sep}t={int(start)}s", ids))
    points.sort(key=lambda p: p.start)
    if len(points) > SUMMARY_MAX_POINTS:
        warnings.append(f"Model returned {len(points)} points; kept the first {SUMMARY_MAX_POINTS}.")
        points = points[:SUMMARY_MAX_POINTS]
    return (data.get("summary") or "").strip(), points, warnings


def wrong_language(summary: str, points: list, target_lang: str) -> bool:
    """True if the output is clearly not in the requested language (models occasionally answer in the
    transcript's language despite the instruction — observed once in 10 real runs)."""
    ratio = arabic_ratio(summary + " " + " ".join(p.point for p in points))
    if target_lang == "ar":
        return ratio < 0.5
    if target_lang == "en":
        return ratio > 0.2
    return False


def summarize(segments: list[Segment], target_lang: str, video_url: str, title: str | None = None,
              models: list[str] | None = None) -> tuple[Summary, list[dict]]:
    lang_name = LANG_NAMES.get(target_lang, target_lang)
    system = SYSTEM.format(lang=lang_name, min_p=SUMMARY_MIN_POINTS, max_p=SUMMARY_MAX_POINTS)
    base = (f"Video title: {title}\n\n" if title else "") + "Transcript (numbered lines):\n" + numbered_transcript(segments)
    reminder = f"\n\nWrite the summary and every key point in {lang_name}."
    total_words = sum(len(s.text.split()) for s in segments)
    usages: list[dict] = []
    feedback = ""
    for attempt in (1, 2):
        try:
            data, usage = llm.generate_text_json(models or TEXT_LLM_MODELS, system, base + feedback + reminder, SCHEMA, "summary")
        except llm.AllModelsFailed as e:
            raise PipelineError(ErrorCode.SUMMARY_FAILED, "Summary generation failed on all models.", {"errors": e.errors}) from e
        usages.append(usage.to_dict())
        summary, points, warnings = validate(data, segments, video_url)
        if summary and wrong_language(summary, points, target_lang):
            if attempt == 2:
                raise PipelineError(ErrorCode.SUMMARY_FAILED, f"The model kept answering in the wrong language (expected {lang_name}).",
                                    {"target_language": target_lang})
            feedback = f"\n\nYour previous answer was not in {lang_name}. Rewrite the summary and all key points in {lang_name}."
            continue
        if not data.get("enough_content", True):
            warnings.append("Model reported the transcript has too little content for a reliable summary.")
        if summary and len(points) >= SUMMARY_MIN_POINTS:
            return Summary(target_lang, summary, points, usage.model, warnings), usages
        if summary and points and total_words < 150:  # genuinely short video: accept fewer points, say so
            warnings.append(f"Short transcript ({total_words} words): only {len(points)} key point(s) possible.")
            return Summary(target_lang, summary, points, usage.model, warnings), usages
        feedback = (f"\n\nYour previous answer had only {len(points)} valid key points. Return {SUMMARY_MIN_POINTS}-"
                    f"{SUMMARY_MAX_POINTS} points, each citing existing line ids (0-{len(segments) - 1}).")
    raise PipelineError(ErrorCode.SUMMARY_FAILED, "The model could not produce a valid grounded summary.",
                        {"valid_points": len(points), "warnings": warnings})
