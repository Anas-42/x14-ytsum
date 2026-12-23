"""Step ⑤: line-by-line translation that preserves timestamps.

Lines are sent in id-tagged batches; the model must return exactly one translation per id.
Missing ids are retried once; still-missing lines keep the original text and are flagged —
the translation is never silently shorter than the transcript.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from . import llm
from .config import MAX_PARALLEL_WINDOWS, TEXT_LLM_MODELS, TRANSLATE_BATCH_CHARS
from .schema import Segment
from .summarize import LANG_NAMES

SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["id", "text"],
            },
        }
    },
    "required": ["translations"],
}

SYSTEM = """You are a professional subtitle translator. Translate each numbered line into {lang}.
Rules:
- Return exactly one translation per input id, same ids, same order. Do not merge, split, skip or add lines.
- Translate faithfully and naturally; keep names, numbers and technical terms accurate.
- Do not add explanations or content that is not in the line.
- Lines may be fragments of sentences; translate them as fragments."""


def make_batches(segments: list[Segment], max_chars: int = TRANSLATE_BATCH_CHARS) -> list[list[int]]:
    batches, cur, size = [], [], 0
    for i, s in enumerate(segments):
        if cur and size + len(s.text) > max_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(s.text)
    if cur:
        batches.append(cur)
    return batches


def _translate_ids(ids: list[int], segments: list[Segment], system: str, models: list[str]) -> tuple[dict[int, str], list[dict]]:
    user = "\n".join(f"[{i}] {segments[i].text}" for i in ids)
    data, usage = llm.generate_text_json(models, system, user, SCHEMA, "translate")
    wanted = set(ids)
    out = {t["id"]: t["text"].strip() for t in data.get("translations", []) if t.get("id") in wanted and (t.get("text") or "").strip()}
    return out, [usage.to_dict()]


def translate(segments: list[Segment], source_lang: str | None, target_lang: str,
              models: list[str] | None = None) -> tuple[list[Segment] | None, list[dict], list[str]]:
    """Returns (translated_segments or None if same language, usages, warnings)."""
    if source_lang and source_lang == target_lang:
        return None, [], [f"Transcript is already in '{target_lang}'; no translation needed."]
    models = models or TEXT_LLM_MODELS
    system = SYSTEM.format(lang=LANG_NAMES.get(target_lang, target_lang))
    batches = make_batches(segments)
    result: dict[int, str] = {}
    usages: list[dict] = []
    warnings: list[str] = []

    def run(ids):
        try:
            return _translate_ids(ids, segments, system, models)
        except llm.AllModelsFailed as e:
            return {}, [], e.errors

    with ThreadPoolExecutor(max_workers=MAX_PARALLEL_WINDOWS) as pool:
        for r in pool.map(run, batches):
            got, u, *err = r
            result.update(got)
            usages.extend(u)
            if err:
                warnings.append(f"Translation batch failed: {'; '.join(err[0])[:200]}")

    missing = [i for i in range(len(segments)) if i not in result]
    if missing:  # one corrective pass for anything the model skipped
        for ids in make_batches([segments[i] for i in missing]):
            real = [missing[j] for j in ids]
            try:
                got, u = _translate_ids(real, segments, system, models)
                result.update(got)
                usages.extend(u)
            except llm.AllModelsFailed:
                pass
        still = [i for i in range(len(segments)) if i not in result]
        if still:
            warnings.append(f"{len(still)} line(s) could not be translated and are shown in the original language.")

    translated = [Segment(s.start, s.end, result.get(i, s.text)) for i, s in enumerate(segments)]
    return translated, usages, warnings
