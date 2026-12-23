# Feasibility Experiments (2026-12-23)

All results below were produced on a home connection (Apple M1) with free-tier keys. Scripts: `scratch/exp_*.py`.

## A. Caption retrieval (`youtube-transcript-api` 1.2.6)
- Test video: dQw4w9WgXcQ (3:33). Listed 6 tracks; library distinguishes manual (`is_generated=False`) vs auto-generated tracks.
- Fetch time: 2.6 s. Captions contain non-speech markers (e.g. `[♪♪♪]`) → must be stripped before the "no speech" check.

## B. Gemini models with a YouTube URL as input
| Model | Result |
|---|---|
| gemini-transcribe-1 | Does NOT ingest YouTube URLs (1 prompt token, empty output). Docs: requires audio (Files API / inline / URL ≤15 MB / GCS). Word-level timestamps, up to 8 h, ~$0.19/h paid, free tier available. |
| gemini-3.5-flash | 503 "high demand" at time of test |
| gemini-3.8-flash | 503 "high demand" at time of test |
| gemini-3.5-flash-lite | Works, 3.6 s. First line wrong text + 18 s timestamp error; later lines drift +3–4 s by 01:30 |
| gemini-3-flash-preview | Works, 17.3 s. Text matches human captions; timestamps within ~1 s |

Note: gemini-transcribe-1 / gemini-3.5-transcribe require API version `v1beta` (v1 returns 404).

## C. Clipping + low frame rate (gemini-3-flash-preview, YouTube URL)
| Setting | Video tokens (3:33 video) | Timestamp accuracy |
|---|---|---|
| Default | 19,387 | ~1 s |
| fps=0.1, media_resolution=LOW | 6,712 (−65%) | ~1 s |
| Clip 60–120 s, fps=0.1, LOW | 1,897 | ~2 s; timestamps returned as ABSOLUTE video time |

Thinking tokens: 2,445 (full) / 1,096 (clip) — wasted for transcription → reduce thinking level.

## Implications for design
- Transient 503s are real → retries with backoff + model fallback list are required, not optional.
- Model choice changes timestamp accuracy materially → measure, and default to the accurate model.
- Long videos can be split into time windows on the YouTube URL itself (no download) and processed in parallel.
- Caveat: test video is music; speech-heavy and Arabic videos still to be measured.

## Findings during implementation
- **AI Studio (Gemini) API keys are rejected by the YouTube Data API** (401 "API keys are not supported by this API"). A separate Google Cloud API key restricted to YouTube Data API v3 is required.
- **YouTube Data API cannot distinguish private vs deleted vs non-existent videos** (all return zero items with an API key) → single honest error `VIDEO_UNAVAILABLE`.
- **24/7 live stream (jfKfPfyJRdk) is reported as `liveBroadcastContent: none` with duration PT33778H (~3.9 years).** The live flag alone is unreliable → added `liveStreamingDetails` check and a `MAX_VIDEO_DURATION_S` guard (default 4 h) → `VIDEO_TOO_LONG`. This stream was caught by the duration guard.
- **Caption scraping got blocked from a residential (home) IP.** After ~10 caption-list requests in quick succession (test-video search), `youtube-transcript-api` began returning `RequestBlocked` for newly requested videos, while a very popular video (dQw4w9WgXcQ) still worked — suggesting per-request bot scoring rather than a full IP ban. Still blocked ~15+ min later. Implication: the unofficial caption endpoint is unreliable even off-cloud; it must never be the only source, and request volume to it must be minimised.
- **Official `captions.list` works with a plain API key for third-party videos** (50 quota units), returning language + `trackKind` (`standard` = human, `asr` = auto). It is never IP-blocked. → Design change: list tracks officially first; skip the unofficial endpoint entirely when no tracks exist; only use it to download a track known to exist.
- **Language metadata is unreliable in both directions:** Arabic videos labelled `en-US` (1u36eUZW9F0, duU87ZbG4rU), an English video whose auto track is labelled Zulu (S3_l9Q-fBZk), `zxx` labels on speech videos. → Spoken language is inferred from multiple signals; disagreement downgrades caption quality to "low".
- Quota note: captions.list (50 units) + videos.list (1 unit) ≈ 51 units/video → default 10,000 units/day ≈ 196 videos/day. **500 videos/day requires a quota increase** (free, via YouTube API compliance audit) — relevant for the production architecture.
- **Switching network (phone hotspot = new IP) immediately bypassed the caption block** → confirms the block is IP-reputation based.
- **Try 1 on real Arabic videos (hotspot):** ZXfhxq-0fgE → captions_manual/high (80 segs, 3.0 s); KW9YVRiNAqE → captions_auto/low (984 segs, 35 min, 4.7 s); MOm8GWHuTbI → captions_manual/high (359 segs, 45 min, 7.0 s).
- Observed in real Arabic captions: (a) TED subtitle **credit lines** ("المترجم: … المدقّق: …") appear as segments → now stripped; (b) **auto-caption error example** (KW9YVRiNAqE @7s: "معانا الشرق احمد طارق خليل", likely a mis-recognition — unverified by listening); (c) **human Arabic captions use ه for ة** ("القدره") → WER normalisation must unify ة/ه (plus أ/إ/آ→ا, ى→ي, remove diacritics/tatweel) or it will unfairly penalise ASR systems.

## D. Try 2 (Gemini YouTube-URL transcription) on real Arabic — reliability findings
- **ZXfhxq-0fgE (5:47, AR):** 41 segments, 13.5 s, gemini-3-flash-preview. First line 7.0 s vs human caption 7.7 s. Wording differs from the human track ("إنها" vs "الساعة تشير إلى") — the human track may be a translation script rather than verbatim (TED-Ed); reference videos for WER must be checked for verbatim captions. ~32 input tokens/s (audio-rate) with fps=0.1 + LOW resolution; 0 thinking tokens with MINIMAL.
- **Silent truncation ("laziness"):** 9hz6WiWEBA4 (16:35, AR, no captions) with 15-min windows: Gemini transcribed 0:00–5:42 then **silently skipped to 15:02** (9+ min missing, no error); runs were non-deterministic (32 vs 67 segments); 73 words/min.
  Even with 5-min windows, gaps appeared (6:38–10:00, 11:57–15:00).
  **Fix: 5-min windows + gap detection (>45 s without speech) + one re-transcription of each gap.** Result: 182 segments, 2,519 words (152 words/min), no gaps > 30 s; 74 segments recovered.
- **Concurrency bug:** parallel windows raced creating the Gemini client; the discarded client's destructor closed the shared HTTP connection → "Cannot send a request, as the client has been closed". Fixed with a locked singleton.
- **Fallback model incompatibility:** gemini-3.8-flash rejects `thinking_level=MINIMAL` (HTTP 400) → retry with LOW.
- **Free-tier daily quota:** `GenerateRequestsPerDayPerProjectPerModel-FreeTier`, **quotaValue 20 requests/day per model** (gemini-3-flash), retryDelay 76,591 s. Quotas are per model (gemini-3.8-flash still worked). → Daily-quota circuit breaker added (skip exhausted model immediately; never retry a daily limit). Client-side rate limiter (GEMINI_MAX_RPM) + honouring server RetryInfo added for per-minute limits.
- Network: one `ConnectError: No route to host` on phone hotspot → generic exceptions are retried with backoff.
- **More models, same reference test (dQw4w9WgXcQ 0–100 s, fps 0.1, LOW):** gemini-3.6-flash → timestamps within ~1 s of human captions, text correct, 5.3 s. gemini-3.8-flash and gemini-3.7-flash → 503 "high demand" (3.8-flash: 3rd time today). → Rotation order: 3-flash-preview, 3.6-flash, 3.8-flash, 3.7-flash, 3.5-flash.
- **Decision: PoC stays 100% on free tiers.** Free capacity = 20 req/day × each model in the rotation; long videos can use the audio path (gemini-transcribe-1 / Deepgram free credit / Groq free) which needs 1 request per video instead of ~1 per 5 minutes.

## E. Try 3 (audio download + ASR)
- **yt-dlp 2026.12.12 (+ yt-dlp-ejs, Deno 2.9.10) download blocked immediately** on a phone-hotspot IP: "Sign in to confirm you're not a bot" for clients default/android_vr/tv/mweb; web_embedded → "Requested format is not available". Confirms the assignment's warning: audio acquisition is the least reliable path even off-cloud. Next step: PO-token provider (bgutil, local Docker) — pending user approval.
- **ASR backends tested on synthetic Arabic audio** (macOS `say -v Majed`, 33.8 s incl. 8 s silence) — tests mechanics only, NOT accuracy (synthetic voice):
  - Groq whisper-large-v3: 1.2 s, full-sentence segments, standard orthography; **segment after silence starts at 16.2 s while speech starts ~24 s** (Whisper absorbs leading silence into segment start).
  - Deepgram nova-3 (ar): 1.9 s, correct start after silence (24.4 s); **fragmented utterances** (merged into sentences in code); **normalises orthography** (ة→ه, ى→ي, أ→ا) → WER normalisation required; one utterance end overlapped the next (clamped).
  - Neither hallucinated text in the 8 s silence. Both misheard "الاصطناعي" (likely the synthetic voice).
  - Deepgram output varied slightly between identical calls; in one run a word appeared missing from the merged transcript — not reproducible in 2 further runs; flagged for observation in real-video tests.
- Chunking verified: 33.8 s audio cut into 15 s chunks with 5 s overlap → merged with no duplicated or missing sentences.

## F. Pipeline manager + text stage (while YouTube blocked both scraping paths)
- **Both unofficial paths blocked on the hotspot IP too** (a few hours after it initially worked): captions → `RequestBlocked`; yt-dlp → "Sign in to confirm you're not a bot". Pipeline returned `ALL_SOURCES_FAILED` with each reason; for 9hz6WiWEBA4 it correctly skipped scraping (official captions.list = no tracks). → Two residential/mobile IPs blocked within hours: the only reliable acquisition path observed is the compliant Gemini YouTube-URL path.
- Docker Desktop engine became unresponsive after the disk-full event (PO-token helper not yet started).
- **Text stage, end-to-end without YouTube** (88 s synthetic Arabic audio → Groq whisper-large-v3 → translate EN → summary EN): ASR 1.8 s / 11 segments; translation 19.2 s; summary 24.4 s, 7 grounded key points, chronological, ids valid. gemini-3.6-flash: 503 then daily quota → automatic fallback to gemini-3.5-flash-lite.
  - Whisper produced a 30 s first segment, dropped the first word and garbled its end ("…تتحول إلى كهرباء") → two key points share timestamp 00:00. Improvement: split long ASR segments using word-level timestamps.
- Correction/context: the phone hotspot's data allowance ran out during this period (explains the Docker image pull hanging). YouTube's error replies were genuine responses, so blocking was real.
- **University Wi-Fi (3rd network): also blocked** — captions `RequestBlocked`, yt-dlp "Sign in to confirm you're not a bot" on first request. → Unofficial access blocked from residential, mobile and university networks within one day.

## G. First full end-to-end CLI run (uni Wi-Fi, free tier nearly exhausted)
- `python -m ytsum https://www.youtube.com/watch?v=ZXfhxq-0fgE --lang en` → captions **failed** (RequestBlocked, 1.6 s) → **gemini_video ok** (247 s) → translation AR→EN → summary with 7 grounded key points. Total **263.3 s**; est. **$0.028** at paid list prices (actual $0).
  - Within the run the client switched models automatically: 3-flash-preview (daily quota) → 3.6-flash (daily quota mid-run) → 3.8-flash (MINIMAL thinking rejected → LOW; one 503 retry); text tasks: 3.5-flash-lite (one 503 retry). Time dominated by quota/overload handling, not processing.
- Repeat request (different URL form `youtu.be/…`) → **served from cache in 0.001 s**.
- **PO-token provider (bgutil-ytdlp-pot-provider 2.0.2, local Docker, 127.0.0.1:4416) did NOT bypass the block** on university Wi-Fi: provider detected by yt-dlp (`bgutil:http-2.0.2`), but "Sign in to confirm you're not a bot" is returned for default, `mweb` and `web` clients before any PO token is used → the block is IP-reputation based. Remaining options: different/residential IP (proxy — paid), or authenticated cookies (risk of Google account ban; never acceptable for production).
- **Datacenter IP test (commercial VPN "X-VPN", exit = Akamai Connected Cloud / Linode, Germany):** captions → `RequestBlocked`; yt-dlp → "Sign in to confirm you're not a bot". This directly reproduces the assignment's "server environments are often blocked". Timeline note: the VPN was switched on only for this test; all earlier blocks (home, hotspot, university) happened without it.

## H. Try 3 end-to-end on a real video (hotspot reconnected → new IP, Emirates Internet, no VPN)
- Fresh mobile IP: captions ✅ (KW9YVRiNAqE, 2.8 s, auto-Arabic correctly graded low → used as fallback backup) and yt-dlp ✅ (6.5 MB audio for 5:47).
- `--sources audio_asr` on ZXfhxq-0fgE → yt-dlp → ffmpeg → Groq whisper-large-v3 → translate → summary: **83.1 s, est. $0.0171**, 6 grounded key points. Temp audio deleted (0 leftover dirs).
- **Cross-source consistency:** key-point timestamps from the Gemini route (G) and the download+Whisper route agree within ~2 s (01:01/01:00, 02:13/02:11, 03:54/03:52, 04:35/04:36) and the summaries agree in substance → evidence of grounding.
- Interpretation: blocking is per-IP reputation; a reconnected mobile connection got a clean IP immediately.

## I. Arabic WER benchmark (paid Gemini tier, 2026-12-23)
- Results and caveats: `docs/PROVIDERS.md` §3; scores in `results/benchmark/<video>.json` (raw transcript texts are kept out of the repo because they are third-party content; regenerate with `benchmark/arabic_wer.py`).
- Word-weighted WER/CER: gemini-transcribe-1 29.0/15.2 · Deepgram 30.6/15.8 · YouTube auto 31.2/17.2 · Gemini URL 31.4/17.9 · Whisper-v3 44.1/30.1.
- References rewrite dialect as MSA → absolute WER pessimistic. Whisper drops content → ASR order flipped to Deepgram first.
- Gemini URL on R78EMM01urw skipped 3:25–11:08 inside one window; **gap refill recovered 42 segments** → the refill mechanism proved itself on real data.
- Bug found while running: cost lookup crashed on usage records without a `provider` field → fixed (`.get`).
- Mid-run, YouTube blocked caption requests from the hotspot again (IpBlocked) while yt-dlp downloads still worked.
