# Test Video Candidates

Selected using **only the official YouTube Data API** (`search.list`, `videos.list`, `captions.list`)
on 2026-12-23. Caption tracks: `MAN` = human-made (`trackKind=standard`), `asr` = auto-generated.

## Proposed test set

| # | Video | Lang | Length | Caption tracks | What it tests |
|---|---|---|---|---|---|
| 1 | RcGyVTAoXEU — Kelly McGonigal, TED | EN | 14:29 | en:MAN, en:asr (+50 translations) | Happy path: human captions (Try 1) |
| 2 | GOqEl4ADyVk — Tom Holland interview | EN | 1:50:52 | en:asr only | **>60 min**, English auto captions accepted |
| 3 | ZXfhxq-0fgE — procrastination explainer | AR | 5:47 | ar:MAN, ar:asr, en:MAN | Arabic human captions; benchmark (MAN = reference) |
| 4 | MOm8GWHuTbI — AI & the future of humans (doc) | AR (MSA) | 45:25 | ar:MAN, ar:asr | Benchmark (MSA); long-ish Arabic |
| 5 | KW9YVRiNAqE — "Kalam El Mal" podcast | AR (Egyptian) | 35:05 | ar:asr only | Arabic auto captions → low confidence → escalate to Try 2 |
| 6 | 9hz6WiWEBA4 — grammar lesson (teacher) | AR (Egyptian/MSA) | 16:35 | **none** | **No captions at all** → Try 2 |
| 7 | oRZfDIy_nZE — "Al-Hanouf" podcast | AR | 1:17:22 | ar:asr only | **>60 min Arabic without human captions** → chunked Try 2 (hardest case) |

## Error / edge cases

| Input | Expected |
|---|---|
| `AAAAAAAAAAA` | VIDEO_UNAVAILABLE |
| `jfKfPfyJRdk` (24/7 lofi stream) | VIDEO_TOO_LONG (verified) |
| `not a link`, vimeo link | INVALID_URL (verified) |
| Instrumental / music-only video (TBD) | NO_SPEECH, no summary |

## Metadata traps found (evidence that labels can't be trusted)
- `1u36eUZW9F0` — Arabic TEDx talk, `defaultAudioLanguage=en-US`, tracks ar:MAN ar:asr.
- `S3_l9Q-fBZk` — English interview whose only auto track is labelled `zu` (Zulu).
- `luGMkYl6QpU` — search filter "has captions" matched, but human tracks are en/tr; Arabic is asr only.
- `duU87ZbG4rU` — Arabic children's story with `defaultAudioLanguage=en-US`; `cp1rweMWAwQ` labelled `zxx`.

## Spare candidates
- AR human captions: StxJGH-ffrI (16:28), R78EMM01urw (11:08), pQSzrbIet8Q (14:38), gFoemM1yuec (45:22), eBbMkj_Fyxo (52:06)
- AR >60 min human captions: 5Jvo4Uwutrc (1:13:41, ar:MAN only)
- AR no captions: fyHqHof8-xU (18:09)
- AR asr only: -TELyWBEVGg (1:10:40), 3kRDtIO6OYQ (38:00)
