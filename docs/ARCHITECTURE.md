# Architecture: from PoC to 500 videos/day

**Goal:** run the PoC as a production service (iOS + web) for about **500 videos/day** in Arabic and English. Numbers are **measured** in our runs (TEST_RESULTS.md), **verified** from public sources on 2026-12-23, or marked as **assumptions**. Sources and detail: ARCHITECTURE_DETAILED.md.

## 1. Key decisions

1. **Compliant path first.** `videos.list` pre-flight → human captions → **Gemini reads the public YouTube URL** (Google fetches the video; we download nothing) → a second ASR provider. Scraping and downloading were blocked on 4 networks in one day; Gemini never was. Gemini's URL input is a **preview feature** that can change or be rate-limited, and whether Google's terms allow it at ~500 videos/day is [TODO: confirm with Google / Gemini API terms]. If it fails, the job goes to the second ASR provider. That provider needs audio, so for third-party videos it is enabled **only after legal review**. Until then the user gets a clear error.
2. **Automatic, visible fallbacks.** Every result records the steps tried, why each failed, the time and the cost (already in the PoC).
3. **One asynchronous job per video,** not per request. The transcript is cached per video; the translation and summary per video and language.
4. **Cost:** ≈ **$0.21 per video hour** for AI/APIs; **≈ $1,100–1,300/month** in total at the base load.

## 2. Load and limits

| Item | Value | Basis |
|---|---|---|
| Requests | 500/day ≈ 21/h; plan for 3× peak | brief + assumption |
| Fresh videos / video hours | ~400/day after 20 % cache hits; ~4,000 h/month (avg 20 min) | assumption |
| Latency | cached < 0.01 s; captions 10–30 s; Gemini 30–90 s (77-min video: 86 s); audio 50–60 s | measured |
| Max length | 4 h guard; Gemini paid tier has no length limit | PoC + verified |

A 4-hour video (the cap) is split into 48 five-minute windows processed in parallel (Section 3). At ≈ $0.21 per video hour it costs about **$0.84**. Compute is not the bottleneck; **external quotas are**. `videos.list` costs 1 unit. If we also call `captions.list` (50 units) as an optional hint, a fresh video costs **51 units** [TODO: confirm quota cost per call against current YouTube Data API docs]. That is ≈ 20,400 units/day against a default of 10,000, so a **quota extension and Google's compliance audit** are required. The Gemini free tier (20 requests/day per model) is too small, so the **paid tier is required**.

## 3. Architecture

![Production architecture (dashed = optional audio path, off by default)](architecture.png)

| Component | Role |
|---|---|
| API service + gateway | Auth, per-user quota, URL check, cache lookup; returns a cached result or a `job_id` |
| Redis + task queue | Hot cache and a **single-flight lock per video**, so many users asking for one video create one job. Cloud Tasks / Pub/Sub: idempotent stages, backoff, dead-letter queue |
| Transcript worker | The PoC's fallback manager plus **circuit breakers** per source; long videos are split into 5-min windows processed in parallel |
| Text worker | Translation, then a summary whose key points must **cite transcript lines** (validated); timestamps come from code, never from the model |
| Storage | Postgres (jobs, users, **cost ledger per job**), object storage (JSON); YouTube data refreshed or deleted within 30 days (Developer Policies III.E.4.c) |
| Delivery and monitoring | Push / SSE when done. Alerts on block rate per source, fallback mix, cost per video, quota and p95 latency; weekly quality sample with human review of Arabic |

## 4. Fallback chain

| # | Step | Speed (measured) | Reliability | Cost / video h | Why here |
|---|---|---|---|---|---|
| 0 | Pre-flight: `videos.list` | ~1 s | official API | 1 quota unit | Returns existence, privacy status, live status and duration, so private, live and too-long videos are rejected before any paid step. Caption-track availability for third-party videos is **not** guaranteed by this call |
| 1 | Human captions | 2–3 s | scraping blocked in bursts → vendor/proxy | $0 (vendor ≈ $0.006/video) | Fastest, cheapest, most accurate |
| 2 | **Gemini reads the YouTube URL** | 20–44 s for 17–77 min | never blocked in our tests; preview feature, may change or be rate-limited | ≈ $0.16 | Main no-caption path; no download |
| 3 | Second ASR provider (Deepgram → Whisper) on audio | 25–36 s for 10–17 min | needs audio: download blocked without proxy; ToS conflict | ≈ $0.26 + proxy ≈ $0.21 | Fallback if Gemini fails; enabled only after legal review |
| ✗ | No speech found | – | – | – | Stop with `NO_SPEECH`; never invent a summary |

Text stage: translation ≈ $0.11–0.15/h (only when needed); summary ≈ $0.02–0.04/h. Arabic auto-captions are only a backup (dialect errors).

## 5. Arabic speech recognition and compliant audio

| System | WER | CER | $ / h |
|---|---|---|---|
| gemini-transcribe-1 | 29.0 % | 15.2 % | ≈ 0.19 |
| Deepgram nova-3 | 30.6 % | 15.8 % | 0.26 |
| YouTube auto-captions | 31.2 % | 17.2 % | 0 |
| Gemini (YouTube URL) | 31.4 % | 17.9 % | ≈ 0.15 |
| Groq Whisper large-v3 | 44.1 % (drops 17 % of words) | 30.1 % | 0.11 |

*2 Arabic videos, 1,878 words; differences under ~2 points are not significant.* gemini-transcribe-1, Deepgram and the Gemini URL path perform about the same on this sample; only Whisper is clearly worse. The references rewrite dialect as Modern Standard Arabic, so absolute WER is pessimistic. **Compliant ways to get audio:** (1) the Gemini YouTube-URL input (public videos, no download); (2) creator OAuth (`captions.download` on their own videos); (3) user uploads. Downloading with yt-dlp breaks YouTube's ToS (Developer Policies III.E.1.a, III.I.7), so it stays behind a flag pending legal review. Built in the PoC: a language-detection guard (Gulf Arabic once detected as Swedish, now fixed). **Next:** a 30–50 video dialect test set to choose a provider per dialect.

## 6. Providers and monthly cost

**Paid providers:**
- **Gemini API paid tier** (required: transcription, translation, summary).
- A **caption vendor** such as Supadata ($17 per 3,000 videos).
- After legal review: **Deepgram** ($0.258/h) and a **residential proxy** ($2–4/GB).

[TODO: re-verify model names and prices against official pricing pages; list in change log.]

| Scenario (assumptions) | Video h / month | AI + APIs | After the 2027-01-01 text price rise |
|---|---|---|---|
| Low: 10 min avg, 30 % cache, 2 % audio | 1,750 | $308 | $452 |
| **Base: 20 min avg, 20 % cache, 35/60/5 % captions/Gemini/audio** | 4,000 | **$857** | $1,237 |
| High: 40 min avg, 10 % cache, 10 % audio | 9,000 | $2,328 | $3,300 |

**Infrastructure (estimate):** Cloud Run, Postgres, Redis, storage, logging and the caption vendor: ≈ **$220–420/month**. **Base total ≈ $1,100–1,300/month (≈ $0.08 per request).** The gemini-3.6-flash text price doubles on 2027-01-01. Mitigation: flash-lite for translation, after an Arabic quality check. Cost controls: the 4 h limit, per-user quotas, shared caching and a daily budget alert.

## 7. Risks

| Risk | Mitigation |
|---|---|
| **YouTube blocking** (home, mobile, university and datacenter IPs) | Gemini URL as the main path, official API before scraping, caption vendor, circuit breakers |
| **YouTube ToS / API audit** | No download by default, no audio storage, 30-day refresh, quota audit, legal review before enabling audio |
| **Gemini URL dependency** (preview, may change or be rate-limited; terms at scale [TODO: confirm]) | Pinned models, rate-limit monitoring, second ASR provider (after legal review), clear error otherwise |
| **Arabic quality** (~30 % WER, dialects, misdetected language) | Language guard, auto-captions only as backup, dialect test set |
| **AI hallucination** | Key points must cite lines, timestamps from code, `NO_SPEECH` instead of guessing, weekly sampling |
| **App Store** | 5.2.3 bans downloading YouTube media → the app sends a URL and shows text plus the official player. 5.2.2: permitted access only. 5.1.2(i): consent naming the AI provider. 4.1(c): no "YouTube" in the app name |

## 8. YouSumm: reverse-engineered workflow

Public pages only: website, App Store, Google Play, privacy policy, headers. The app has no free trial.

| Finding | Type |
|---|---|
| Needs existing captions: the developer replied that *"YouSumm needs the video to have subtitles in order to transcribe it"* (App Store, 2025-08-06) | Verified |
| Processing runs on a server (developer reply about "a temporary backend issue") | Verified |
| Claims "10+ languages"; **Arabic not mentioned**; exports TXT/SRT/VTT; ≈ $5.99/week to $59.99/year; 4.6★ (203) | Verified |
| Static Next.js marketing site; privacy policy names only Google Analytics and store payments, no AI provider | Verified |
| Workflow: URL → server fetches YouTube's caption track → LLM summary → export; **no speech recognition** | Inferred |
| Black-box test (one-week subscription) | [TODO: insert results if I run the one-week subscription test: latency vs video length, no-caption video, Arabic video, private video] |

**What this means for us:** YouSumm appears to be captions-only. Our design covers the gaps: **videos without captions, Arabic dialects, and timestamped key points grounded in the transcript.**

## 9. Next steps (estimate, 2 engineers, ~8 weeks)

| Weeks | Work |
|---|---|
| 1–2 | Queue and workers, Postgres/Redis, single-flight lock, auth and quotas, cost ledger; load test at 3× peak |
| 2–3 | YouTube quota audit, Gemini paid tier and terms check, caption vendor, legal decision on the audio path |
| 3–4 | Arabic dialect test set; A/B routing tests |
| 4–6 | iOS app (URL in, text out, embed player, consent screen) and web app; App Review preparation |
| 6–8 | Dashboards and alerts, beta with real users, cost tuning |
