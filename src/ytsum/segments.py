"""Keep every transcript line short (≤ MAX_SEGMENT_S, default 10 s) so timestamps are precise.

Why: a line has one timestamp (its start). Deepgram "utterances" only break on pauses, so a fluent
speaker produced 40–57 s lines (JTBWXcLXKD8) — clicking a line or a key point built on it could land
up to a minute early. Two tools:

  words_to_lines()   exact: rebuild lines from per-word timings (Deepgram, Whisper)
  split_long()       approximate: split an over-long line at word boundaries and interpolate times
                     by text length (captions, Gemini, cached transcripts) — flagged in warnings
"""

from __future__ import annotations

import math

from .schema import Segment

SENTENCE_END = (".", "?", "!", "؟", "。", "…")
SOFT_BREAK = (",", "،", "؛", ";", ":")


def words_to_lines(words: list[tuple[float, float, str]], max_s: float, max_gap_s: float = 1.0,
                   min_sentence_s: float = 2.5) -> list[tuple[float, float, str]]:
    """Group timed words into lines. A line closes when: the next word would push it past `max_s`,
    a pause > `max_gap_s` follows, or a sentence ends (once the line is at least `min_sentence_s`)."""
    lines: list[tuple[float, float, str]] = []
    cur: list[tuple[float, float, str]] = []
    for w in words:
        if cur:
            too_long = w[1] - cur[0][0] > max_s
            pause = w[0] - cur[-1][1] > max_gap_s
            sentence = cur[-1][2].endswith(SENTENCE_END) and cur[-1][1] - cur[0][0] >= min_sentence_s
            if too_long or pause or sentence:
                lines.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
                cur = []
        cur.append(w)
    if cur:
        lines.append((cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)))
    return _absorb_fragments(lines, max_s)


def _absorb_fragments(lines: list[tuple[float, float, str]], max_s: float, max_words: int = 2,
                      max_frag_s: float = 1.5, max_join_gap_s: float = 2.0) -> list[tuple[float, float, str]]:
    """Join tiny leftover lines (e.g. a lone word before a pause) to the next line, or else the
    previous one, when the result still fits in `max_s`. Seen live: "الذهاب" alone for 0.08 s."""
    out = list(lines)
    i = 0
    while i < len(out):
        s, e, t = out[i]
        if len(t.split()) <= max_words and e - s < max_frag_s and len(out) > 1:
            nxt = out[i + 1] if i + 1 < len(out) else None
            prv = out[i - 1] if i > 0 else None
            if nxt and nxt[0] - e <= max_join_gap_s and nxt[1] - s <= max_s:
                out[i:i + 2] = [(s, nxt[1], f"{t} {nxt[2]}")]
                continue
            if prv and s - prv[1] <= max_join_gap_s and e - prv[0] <= max_s:
                out[i - 1:i + 1] = [(prv[0], e, f"{prv[2]} {t}")]
                i -= 1
                continue
        i += 1
    return out


def _split_text(words: list[str], parts: int) -> list[list[str]]:
    """Split words into `parts` groups of roughly equal character length, preferring to cut right
    after punctuation when one is close to the ideal cut point."""
    total = sum(len(w) + 1 for w in words)
    groups, start = [], 0
    for p in range(1, parts):
        target, acc, best = total * p / parts, 0, None
        for i, w in enumerate(words):
            acc += len(w) + 1
            if i < start:
                continue
            if acc >= target:
                best = i
                break
        if best is None:
            break
        window = max(1, (len(words) - start) // (parts - p + 1) // 4)  # look ±25% of a chunk around the cut
        for j in range(max(start, best - window), min(len(words) - 1, best + window) + 1):
            if words[j].endswith(SENTENCE_END + SOFT_BREAK):
                best = j
                break
        if best + 1 >= len(words):
            break
        groups.append(words[start:best + 1])
        start = best + 1
    groups.append(words[start:])
    return [g for g in groups if g]


def split_long(segments: list[Segment], max_s: float) -> tuple[list[Segment], int]:
    """Split lines longer than `max_s`. Times inside a split line are interpolated by character
    position (approximate). Returns (segments, number of original lines that were split)."""
    out, n = _split_once(segments, max_s)
    for _ in range(3):  # a punctuation-preferring cut can leave a part slightly over; re-split those
        out, more = _split_once(out, max_s)
        if not more:
            break
    return out, n


def _split_once(segments: list[Segment], max_s: float) -> tuple[list[Segment], int]:
    out: list[Segment] = []
    n_split = 0
    for s in segments:
        dur = s.end - s.start
        words = s.text.split()
        if dur <= max_s or len(words) < 2:
            out.append(s)
            continue
        groups = _split_text(words, min(len(words), math.ceil(dur / max_s)))
        total = sum(len(" ".join(g)) for g in groups) or 1
        t, acc = s.start, 0
        for g in groups:
            acc += len(" ".join(g))
            end = s.end if g is groups[-1] else round(s.start + dur * acc / total, 2)
            out.append(Segment(start=round(t, 2), end=end, text=" ".join(g)))
            t = end
        n_split += 1
    return out, n_split
