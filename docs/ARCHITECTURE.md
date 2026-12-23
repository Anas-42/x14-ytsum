# Architecture: from PoC to 500 videos/day

**Goal:** run the PoC as a production service (iOS + web) for about **500 videos/day** in Arabic and English. Numbers are **measured** in our runs (TEST_RESULTS.md, EXPERIMENTS.md), **verified** from public sources on 2026-12-23, or marked as **assumptions**. Longer version with all sources: ARCHITECTURE_DETAILED.md.

## 1. Key decisions

1. **Compliant path first.** Official caption check → human captions → **Gemini reads the public YouTube URL** (Google fetches the video; we download nothing) → audio download + ASR only as an optional last resort. Scraping and downloading were blocked on 4 networks in one day. Gemini never was.
2. **Automatic, visible fallbacks.** Every result records the steps tried, why each failed, the time and the cost. The PoC already does this.
3. **One asynchronous job per video,** not per request. The transcript is cached per video, and the translation and summary per video and language.
4. **Cost:** about **$0.21 per video hour** for AI/APIs, **≈ $1,100–1,300/month** in total at the base load.

## 2. Load and limits

| Item | Value | Basis |
|---|---|---|
| Requests | 500/day ≈ 21/h; plan for 3× peak | brief + assumption |
| Fresh videos / video hours | ~400/day after 20 % cache hits; ~4,000 h/month (avg 20 min) | assumption |
| Latency | cached < 0.01 s; captions 10–30 s; Gemini 30–90 s (77-min video: 86 s); audio 50–60 s | measured |
| Max length | 4 h guard; Gemini paid tier has no length limit | PoC + verified |

Compute is not the bottleneck; **external quotas are**. The YouTube Data API costs **51 units per fresh video** (`videos.list` + `captions.list`). That is ≈ 20,400 units/day against a default of 10,000, so a **quota extension and Google's compliance audit** are required. The Gemini free tier (20 requests/day per model) is not usable, so the **paid tier is required**.

## 3. Architecture

![Production architecture (dashed = optional audio path, off by default)](architecture.png)

| Component | Role |
|---|---|
| API service + gateway | Auth, per-user quota, URL check, cache lookup; returns a cached result or a `job_id` |
| Redis | Hot cache and a **single-flight lock per video**, so 50 users asking for the same video create one job |
| Task queue (Cloud Tasks / Pub/Sub) | One task per stage, idempotent handlers, exponential backoff, dead-letter queue + alert |
| Transcript worker | The PoC's fallback manager plus **circuit breakers** that skip a source while its failure rate is high; long videos are split into 5-min windows processed in parallel |
| Text worker | Translation, then a summary whose key points must **cite transcript lines** (validated, one corrective retry); timestamps come from code, never from the model |
| Storage | Postgres (jobs, users, **cost ledger per job**), object storage (transcript/result JSON); YouTube data refreshed or deleted within 30 days (Developer Policies III.E.4.c) |
| Delivery and monitoring | Push / SSE when done. Alerts on success and block rate per source, fallback mix, cost per video, quota headroom and p95 latency, plus a weekly LLM-judge sample of summaries with human review of Arabic ones |

## 4. Fallback chain

| # | Step | Speed (measured) | Reliability | Cost / video h | Why here |
|---|---|---|---|---|---|
| 0 | Pre-flight: `videos.list` + official `captions.list` | ~1 s | official API | free (quota) | Rejects private, live and too-long videos; shows which caption tracks exist |
| 1 | Human captions | 2–3 s | scraping blocked in bursts → vendor/proxy | $0 (vendor ≈ $0.006/video) | Fastest, cheapest, most accurate |
| 2 | **Gemini reads the YouTube URL** | 20–44 s for 17–77 min | never blocked; preview feature; silent gaps detected and refilled | ≈ $0.16 | Main ASR path: compliant, works without captions |
| 3 | Audio download + ASR (Deepgram → Whisper) | 25–36 s for 10–17 min | blocked without residential proxy; ToS conflict | ≈ $0.26 + proxy ≈ $0.21 | Last resort; off by default |
| ✗ | No speech found | – | – | – | Stop with `NO_SPEECH`; never invent a summary |

Text stage: translation ≈ $0.11–0.15/h (only when needed) and summary ≈ $0.02–0.04/h. Arabic auto-captions are kept only as a backup because of their dialect errors.

## 5. Arabic speech recognition and compliant audio

| System (2 Arabic videos, 1,878 words) | WER | CER | $ / h |
|---|---|---|---|
| gemini-transcribe-1 | **29.0 %** | **15.2 %** | ≈ 0.19 |
| Deepgram nova-3 | 30.6 % | 15.8 % | 0.26 |
| YouTube auto-captions | 31.2 % | 17.2 % | 0 |
| Gemini (YouTube URL) | 31.4 % | 17.9 % | ≈ 0.15 |
| Groq Whisper large-v3 | 44.1 % (drops 17 % of words) | 30.1 % | 0.11 |

The references rewrite dialect as Modern Standard Arabic, so read this as a ranking. **Compliant ways to get audio, in order:** (1) the Gemini YouTube-URL input (public videos; no download); (2) creator OAuth, where `captions.download` works on the creator's own videos; (3) user-uploaded files. Downloading with yt-dlp breaks YouTube's ToS (no downloading, no automated access, Developer Policies III.E.1.a and III.I.7), so it stays behind a flag pending legal review. Built in the PoC: a language-detection guard (Deepgram once heard Gulf Arabic as Swedish, causing a false `NO_SPEECH`, now fixed) and a title-based language hint. **Next:** a 30–50 video dialect test set.

## 6. Providers and monthly cost

**Paid providers:** **Gemini API paid tier** (required: transcription, translation, summary); a **caption vendor** such as Supadata ($17 per 3,000 videos) or a proxy for caption scraping; and, only if the audio path is enabled, **Deepgram** ($0.258/h) and a **residential proxy** ($2–4/GB; ≈ 53 MB per audio hour). Full comparison: PROVIDERS.md.

| Scenario (assumptions) | Video h / month | AI + APIs | After the 2027-01-01 text price rise |
|---|---|---|---|
| Low: 10 min avg, 30 % cache, 2 % audio | 1,750 | $308 | $452 |
| **Base: 20 min avg, 20 % cache, 35/60/5 % captions/Gemini/audio** | 4,000 | **$857** | $1,237 |
| High: 40 min avg, 10 % cache, 10 % audio | 9,000 | $2,328 | $3,300 |

**Infrastructure (estimate):** Cloud Run, Postgres, Redis, storage, logging and the caption vendor come to about **$220–420/month**. That makes the **base total ≈ $1,100–1,300/month (≈ $0.08 per request)**. The gemini-3.6-flash text price doubles on 2027-01-01. The mitigation is moving translation to flash-lite after an Arabic quality check. Cost controls: the 4 h limit, per-user quotas, shared caching, the cost ledger and a daily budget alert.

## 7. Risks

| Risk | Mitigation |
|---|---|
| **YouTube blocking** (seen on home, mobile, university and datacenter IPs) | Gemini URL as the main path, official API before any scraping, caption vendor, circuit breakers |
| **YouTube ToS / API audit** | No download by default, no audio storage, 30-day data refresh, pass the quota audit, legal review before enabling audio |
| **Arabic quality** (~30 % WER, dialects, misdetected language) | Language guard, auto-captions only as backup, dialect test set, per-dialect provider choice |
| **AI hallucination** | Grounded prompt, key points must cite lines, timestamps from code, `NO_SPEECH` instead of guessing, weekly quality sampling |
| **App Store** | 5.2.3 bans apps that download YouTube media → the app sends a URL and shows text plus the official embed player. 5.2.2: use only permitted access. 5.1.2(i): consent screen naming the AI provider. 4.1(c): no "YouTube" in the app name. 1.2: report mechanism |
| **Provider changes** (preview feature, outages, prices) | Pinned models with rotation, second ASR provider, prices in one config file, cost alerts |

## 8. YouSumm: reverse-engineered workflow

Public pages only: website, App Store, Google Play, privacy policy, page headers. The app has no free trial, so we have not tested it hands-on.

| Finding | Type |
|---|---|
| Needs existing captions: the developer replied that *"YouSumm needs the video to have subtitles in order to transcribe it"* (App Store, 2025-08-06) | Verified |
| Processing runs on a server (developer reply about "a temporary backend issue") | Verified |
| Claims "10+ languages"; **Arabic not mentioned**; exports TXT/SRT/VTT; ≈ $5.99/week to $59.99/year; 4.6★ (203) | Verified |
| Static Next.js marketing site; privacy policy names only Google Analytics and store payments, no AI provider | Verified |
| Workflow: URL → server fetches YouTube's caption track → LLM summary → export; **no speech recognition** | Inferred |

**What this means for us:** YouSumm appears to work only with captions. Our design covers the gaps: **videos without captions, Arabic dialects, and timestamped key points grounded in the transcript.** Next step: a one-hour black-box test with one weekly subscription (videos with and without captions, Arabic, 3 h, private), timing latency against video length.

## 9. Next steps (estimate, 2 engineers, ~8 weeks)

| Weeks | Work |
|---|---|
| 1–2 | Queue and workers, Postgres/Redis, single-flight lock, auth and quotas, cost ledger; load test at 3× peak |
| 2–3 | YouTube quota audit, Gemini paid tier, caption vendor, legal decision on the audio path |
| 3–4 | Arabic dialect test set; A/B routing tests (auto-captions vs Gemini, Deepgram vs gemini-transcribe) |
| 4–6 | iOS app (URL in, text out, embed player, consent screen) and web app; App Review preparation |
| 6–8 | Dashboards and alerts, beta with real users, cost tuning |
