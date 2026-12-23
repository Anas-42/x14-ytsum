# Architecture: from PoC to 500 videos/day

**Scope:** turn the PoC into a production service (web + iOS) that processes about **500 videos/day** in Arabic and English.
**Evidence rules:** every number is either **measured** (our runs: [TEST_RESULTS.md](TEST_RESULTS.md), [EXPERIMENTS.md](EXPERIMENTS.md), [PROVIDERS.md](PROVIDERS.md)), **verified** (a public source checked on 2026-12-23, URL given) or an explicit **assumption**.

## 1. Summary of decisions

1. **Use the compliant path first.** Order: official caption check → human captions → **Gemini reads the public YouTube URL** (Google fetches the video, nothing is downloaded) → audio download + ASR only as an optional, switchable last resort. Gemini was the only path that was never blocked in our tests. Scraping and downloading were blocked on 4 networks in one day.
2. **Fallbacks are automatic and visible.** Every result records which steps were tried, why each failed or was rejected, the time and the cost. The PoC already does this (T1–T9).
3. **Asynchronous jobs.** One job per *video*, not per request, so many users asking for the same video trigger one transcription. The transcript is cached once per video, and the translation and summary once per video and language.
4. **Expected cost about $0.21 per hour of video** for AI/APIs (measured mix), which is **about $860/month** in the base scenario, plus ≈ $220–420/month of infrastructure (≈ $1,100–1,300/month total).
5. **Main risks:** YouTube's terms and blocking, Arabic dialect accuracy, AI hallucination, and App Store guidelines 5.2.2/5.2.3. Each has a concrete mitigation (§7).

## 2. Load and targets

| Item | Value | Basis |
|---|---|---|
| Requests | 500/day ≈ 21/h average; plan for **3× peak ≈ 1/min** | brief + assumption |
| Fresh videos (after cache) | ~400/day (20 % repeat rate) | assumption |
| Video hours processed | ~4,000 h/month (avg 20 min) | assumption (we tested 5.8–110.9 min) |
| Latency, cached | < 100 ms (PoC: 0.5–3.4 ms) | measured |
| Latency, captions path | ~10–30 s for any length (T1–T3, T6) | measured |
| Latency, Gemini path | ~30–90 s; 77 min video in 86 s total (T7) | measured |
| Latency, audio path | ~50–60 s for 10–17 min (T8, T9) | measured |
| Max video length | 4 h cost guard (Gemini handles up to 3 h per request at low resolution; we use 5-min windows) | PoC config + verified [Gemini docs](https://aistudio.google.com/docs/video-understanding) |

This load is small for compute. The limits that matter are **external quotas**:

- **YouTube Data API.** Each fresh video costs **51 units** (`videos.list` 1 + `captions.list` 50). 400 × 51 ≈ **20,400 units/day**, against a default of **10,000/day**. A **quota extension is required**, and Google grants it only after an **API compliance audit**. That is another reason the production design must not depend on scraping or downloading.
- **Gemini paid tier.** The free tier allows 20 requests/day per model (measured) and 8 h of YouTube video/day. The paid tier has "no limit based on video length" ([verified](https://aistudio.google.com/docs/video-understanding)).

## 3. Architecture

```mermaid
flowchart LR
  C[iOS app / Web] -->|HTTPS| GW[API gateway<br/>auth · per-user quota · rate limit]
  GW --> API[API service<br/>FastAPI on Cloud Run]
  API -->|cache hit| RC[(Redis<br/>hot results · locks · rate limits)]
  API -->|job| Q[[Task queue<br/>Cloud Tasks / Pub/Sub<br/>retries + dead-letter]]
  API --> DB[(Postgres<br/>jobs · results index · users · cost ledger)]
  Q --> PF[Pre-flight worker<br/>videos.list + captions.list]
  PF --> TR[Transcript worker<br/>fallback manager + health-based routing]
  TR --> S1[Captions<br/>vendor API or proxied scrape]
  TR --> S2[Gemini YouTube-URL<br/>5-min windows, parallel, gap refill]
  TR -.optional, flag.-> S3[Audio + ASR<br/>proxy · Deepgram / gemini-transcribe]
  TR --> TX[Text worker<br/>translate · summarize · validate]
  TX --> OBJ[(Object storage<br/>transcripts & results JSON)]
  TX --> DB
  TX -->|push / SSE| C
  subgraph Observability
    M[Metrics · traces · logs<br/>OpenTelemetry → Cloud Monitoring]
    A[Alerts: fallback rate, block rate,<br/>cost/video, quota, p95 latency]
  end
  TR -.-> M
  TX -.-> M
```

**Components (Google Cloud, because two of the three transcript paths and all text tasks run on Gemini):**

| Component | Role | Notes |
|---|---|---|
| API service | Validate URL and language, check the cache, create a job, return `job_id` or the cached result | Stateless; scales to zero |
| Single-flight lock (Redis) | `lock:{video_id}` so 50 users asking for the same viral video create **one** job | Others subscribe to the same job |
| Task queue | One task per stage; **idempotent** handlers (keyed by `video_id + stage + version`) | Exponential backoff; dead-letter queue after N tries; ops alert |
| Transcript worker | The PoC's fallback manager, plus **health-based routing**: a circuit breaker per source skips a path whose recent failure rate is high (e.g. captions blocked) | Windows of long videos are fanned out in parallel |
| Text worker | Translate line by line; summarize with **cited line IDs**; validate (4–8 points, IDs exist, chronological, correct language); one corrective retry | Timestamps always come from code, never from the model |
| Storage | Postgres = jobs, metadata, users, **cost ledger per job**; object storage = transcript/result JSON; Redis = hot cache | Transcripts are cached per video and reused across languages (PoC: T1→T2 style reuse) |
| Delivery | SSE / WebSocket for web; push notification for iOS when the job finishes | Long videos don't block a request |

**Caching and retention.**

- **Keys:** the transcript is cached per `video_id + pipeline version`, and the result per `video_id + language + revision` (forced single-method runs are separate). The PoC already does this.
- **Bad outcomes:** definitive failures (unavailable, no speech) are cached briefly (1–24 h). Temporary failures are never cached.
- **Retention:** YouTube API data is refreshed or deleted after **30 days** (Developer Policies III.E.4.c, [verified](https://developers.google.com/youtube/terms/developer-policies)). Audio is never stored.

**Monitoring (what we would watch).**

- **Per source:** success rate, latency and block rate, so a rising block rate on captions or audio triggers an alert and the circuit breaker.
- **Fallback distribution:** we expect most videos to be served by captions or Gemini.
- **Cost per video and per day:** from the cost ledger, with a budget alert.
- **Quota headroom:** YouTube units and Gemini RPM/RPD.
- **Latency:** p50/p95 per path.
- **Quality:** the share of `NO_SPEECH` / `SUMMARY_FAILED`, plus a **weekly quality sample**: an LLM judge scores 50 random summaries against their transcripts, and a human reviews 10 Arabic ones.

## 4. Fallback chain

| # | Step | Speed (measured) | Reliability (observed) | Cost / hour of video | Why here |
|---|---|---|---|---|---|
| 0 | **Pre-flight**: `videos.list` + official `captions.list` | 0.4–1.2 s | Official API, never blocked | free (51 quota units) | Rejects private/removed/live/too-long videos for free, and tells us *which* caption tracks exist before any scraping |
| 1 | **Human captions** (any language) / non-Arabic auto-captions | transcript stage 2–3 s (T1–T3, T6) | Scraping endpoint **blocked in bursts** on all networks tested → production uses a transcript vendor or proxies | $0 (vendor ≈ $0.006/video, Supadata list price) | Fastest, cheapest and most accurate when human captions exist |
| 2 | **Gemini reads the YouTube URL** (5-min windows, parallel, silent-gap refill) | 20–44 s transcript stage for 17–77 min (T4, T5, T7) | **Never blocked**; preview feature; silent skips detected and refilled (§D, §I) | **≈ $0.16** | Main ASR path: compliant (no download), handles videos without captions, good Arabic (WER ≈ Deepgram) |
| 3 | **Audio download + ASR** (Deepgram nova-3 → Groq Whisper) | 25–36 s for 10–17 min incl. 17–24 s download (T8, T9) | Download **blocked** on 4 networks; needs a residential proxy; ToS conflict | **≈ $0.26** + proxy ≈ $0.21 | Last resort when Gemini is down or rejects the video; switch-off flag |
| – | Arabic **auto-captions** | 2–3 s | available | $0 | Kept only as a **backup** if steps 2–3 fail: often inaccurate for dialect |
| ✗ | **No speech** in an audio source | – | – | – | Stop with `NO_SPEECH`; **never** summarize (E1) |

Text stage (all paths): translation ≈ $0.11–0.15/h (only when the output language differs) + summary ≈ $0.02–0.04/h.

**Routing is data-driven in production.** Two open questions from our benchmark should be settled with an A/B test on real traffic: whether Arabic auto-captions on clean recordings are good enough (they scored ≈ Gemini on two TED talks), and whether `gemini-transcribe-1` (best WER) should replace Deepgram.

## 5. Speech recognition for videos without captions (Arabic focus)

**Measured Arabic accuracy** (2 videos, 1,878 words, human captions as reference; WER / CER):

| System | WER | CER | Words returned | $ / h |
|---|---|---|---|---|
| gemini-transcribe-1 | **29.0 %** | **15.2 %** | 1,863 | ≈ 0.19 |
| Deepgram nova-3 | 30.6 % | 15.8 % | 1,862 | 0.26 |
| YouTube auto-captions | 31.2 % | 17.2 % | 1,842 | 0 |
| Gemini (YouTube URL) | 31.4 % | 17.9 % | 1,817 | ≈ 0.15 |
| Groq Whisper large-v3 | 44.1 % | 30.1 % | **1,552** (drops content) | 0.11 |

The references rewrite dialect as Modern Standard Arabic, so absolute WER is pessimistic for every system. Treat the table as a ranking.

**Compliant audio acquisition, in order of preference:**

1. **Gemini YouTube-URL input.** Google's own service fetches the public video, and we never download or separate the audio. This is why it is step 2. It only works for public videos ([verified](https://aistudio.google.com/docs/video-understanding)). It is a preview feature, so we pin a model and monitor.
2. **Creator-authorised content.** Channel owners connect via OAuth, and `captions.download` works for videos they can edit. This suits a B2B/creator plan.
3. **User-provided files.** The user uploads their own recording, which then goes to any ASR. This is fully compliant.
4. **Downloading with yt-dlp** is **not compliant**. YouTube ToS prohibits download "except as expressly authorized" and access by "automated means". The Developer Policies prohibit storing audiovisual content (III.E.1.a) and separating audio (III.I.7) ([verified](https://developers.google.com/youtube/terms/developer-policies)). It is kept only behind a flag that is off by default, pending legal review.

**Arabic-specific measures (built and tested in the PoC):**

- Arabic auto-captions are treated as low quality.
- A **language-detection guard**: Deepgram once detected Gulf Arabic as *Swedish*, which caused a false `NO_SPEECH` (T9 regression).
- The language is guessed from the title when metadata is missing.
- Text is normalised (ة/ه, أ/ا, ى/ي) before scoring.

**Next:** build a 30–50 video Gulf/Egyptian/Levantine test set with verbatim references.

## 6. Providers and monthly cost

Full comparison: [PROVIDERS.md](PROVIDERS.md). **Recommended paid services:**

| Service | Why it is needed | Price (verified 2026-12-23) |
|---|---|---|
| **Gemini API paid tier** | Required: the free tier is 20 req/day per model and 8 h YouTube/day. Runs transcription (step 2), translation and summary | per token; ≈ $0.16/h transcription, ≈ $0.15/h text |
| **Caption vendor** (e.g. Supadata) *or* residential proxy | Caption scraping is blocked in bursts; a vendor moves that problem off our IPs | Supadata $17/3,000 credits (1 credit per captioned video) |
| **Deepgram** (or gemini-transcribe-1) | Only if the audio fallback is enabled | $0.258/h; gemini-transcribe ≈ $0.19/h |
| **Residential proxy** | Only for the audio path | $2–4/GB (Decodo, Bright Data); ≈ 53 MB/h of audio (T8) → ≈ $0.21/h |

**Monthly AI/API cost:** `scripts/cost_model.py` uses the **measured** per-hour costs and **assumed** volumes.

| Scenario | Avg length | Cache hits | Source mix (captions / Gemini / audio) | Video h / month | AI + APIs | After 2027-01-01 text price rise* |
|---|---|---|---|---|---|---|
| Low | 10 min | 30 % | 45 / 53 / 2 % | 1,750 | **$308** | $452 |
| **Base** | 20 min | 20 % | 35 / 60 / 5 % | 4,000 | **$857** | $1,237 |
| High | 40 min | 10 % | 25 / 65 / 10 % | 9,000 | **$2,328** | $3,300 |

\* gemini-3.6-flash text prices double on 2027-01-01 (PROVIDERS.md §4). Mitigation: move translation to gemini-3.5-flash-lite ($0.30/$2.50 per 1M tokens), which would recover most of the increase. This should be validated on Arabic quality first.

**Infrastructure** (order-of-magnitude **estimate**, not quoted): Cloud Run API + workers $80–150, Postgres (small HA) $50–100, Redis 1 GB $35–50, object storage + egress $10–20, logging/monitoring $20–40, caption vendor ~$25–60. That gives **≈ $220–420/month**.

**Base total ≈ $1,100–1,300/month** (about 4,000–4,800 AED), or **≈ $0.07–0.09 per request**.

**Cost controls:**

- **Video length:** the 4 h limit is already in place.
- **Per-user quotas:** tied to the paid plan.
- **Shared caching:** one job per video, translations reused across users.
- **Spend tracking:** a cost ledger on every job, plus a daily budget alert.

## 7. Key risks

| Risk | Likelihood / impact | Mitigation |
|---|---|---|
| **YouTube blocking** (scraping, downloads) | **High**: observed on home, mobile, university and datacenter IPs in one day | Gemini URL as the main ASR path; official `captions.list` before any scrape; caption vendor; circuit breakers; audio path optional |
| **YouTube ToS / API policy** (download, storage, quota audit) | High impact: loss of API access, legal exposure | No audio download by default; 30-day refresh/delete of API data; no audio storage; pass the **quota-extension audit**; legal review before enabling the audio path |
| **Arabic transcription quality** (dialects, wrong language detection) | Medium: ~30 % WER; one false `NO_SPEECH` found and fixed | Language guard + title hint; Arabic auto-captions only as backup; dialect test set; per-dialect provider choice from the benchmark |
| **AI hallucination** in summaries | Medium | Grounded prompt; **every key point must cite transcript lines** (validated); timestamps from code; `NO_SPEECH` instead of guessing; weekly LLM-judge + human sampling; show "AI-generated" labels |
| **App Store review (iOS)** | High impact: rejection | Guideline **5.2.3** forbids apps that "save, convert, or download media from third-party sources (such as … YouTube …) without explicit authorization" → the iOS app **never downloads**; it sends a URL to our backend and shows text plus the official YouTube embed player. **5.2.2** requires permission under the service's terms → rely on the compliant paths. **5.1.2(i)** requires disclosing data shared "with third-party AI" → consent screen naming Google. **4.1(c)** → don't use "YouTube" in the app name/icon. **1.2** (AI content apps) → report mechanism + contact info ([verified](https://developer.apple.com/app-store/review/guidelines/)) |
| **Provider dependency** (Gemini preview feature, 503s, price changes) | Medium | Model rotation (in PoC), pinned versions, a second ASR provider, a price table in one file, a cost alert |
| **Copyright of displayed transcripts** | Medium | Show the summary + short timestamped excerpts; link/embed the original; honour takedown requests |

## 8. YouSumm: reverse-engineered workflow

**Method.** We read public pages only (website, App Store and Google Play listings, privacy policy, page source and headers). **We did not black-box test the app**: it has no free trial (App Store review: "Paid money because there's no free trial"). The most direct evidence comes from the developer's public replies.

| Finding | Type | Evidence |
|---|---|---|
| Needs existing captions; fails on videos without them | **Verified** | Developer reply (2025-08-06) to "Wouldn't transcribe 4 hour long video": *"YouSumm needs the video to have subtitles in order to transcribe it."* ([App Store](https://apps.apple.com/us/app/yousumm-youtube-transcripts/id6478016236)) |
| Processing happens on their server | **Verified** | Developer reply: *"A temporary backend issue affected transcriptions for a few hours"* (same page) |
| Claims "10+ languages", lists English, Spanish, French, German, Japanese; **Arabic not mentioned** | **Verified** | App Store description |
| Exports transcripts as text / SRT / VTT; "AI-powered summaries"; "Multiple AI models work together" | **Verified** | App Store description; [yousumm.com](https://yousumm.com/) |
| Pricing: iOS subscriptions ≈ $5.99/week to $59.99/year; rating 4.6 (203); Android 1K+ installs | **Verified** | App Store / Google Play listings |
| Website is a static Next.js marketing page; hosted on Firebase Hosting (`x-fh-requested-host` header), Fastly CDN | Verified (Next.js) / **inferred** (Firebase) | Page source `/_next/static/…`; response headers |
| Privacy policy names only Google Analytics + store payments; no AI or ASR processor named | **Verified** | Privacy policy linked from Google Play |
| Workflow: URL → server fetches YouTube's existing caption track (likely an unofficial caption endpoint, because `captions.download` doesn't work for third-party videos) → LLM summary → export | **Inferred** | Fails without subtitles ⇒ no speech recognition; long videos fail through the same path |
| Which LLM, timestamped key points, caching | **Unknown** | Not disclosed publicly |

**What this means for us:** YouSumm appears to be a captions-only pipeline. Our design covers exactly the cases it reportedly can't: **videos without captions** (Gemini URL step and audio step), **Arabic** as a first-class language with dialect handling, and **timestamped key points grounded in the transcript**.

**Black-box protocol for the next step** (≈ 1 hour, one weekly subscription):

1. Submit a captioned video, a no-caption video, Arabic auto-caption-only and Arabic human-caption videos, a 3 h video, a private video and a music video.
2. Record the latency against the video length. Flat latency means captions; latency that scales with length means ASR.
3. Check whether the transcript matches YouTube's caption cue boundaries word for word.
4. Note the error messages.

## 9. Next steps and timeline (estimate, 2 engineers)

| Weeks | Work | Exit criteria |
|---|---|---|
| 1–2 | Production backend: queue + workers, Postgres/Redis, single-flight lock, auth + quotas, cost ledger | Load test at 3× peak; idempotent retries; DLQ alerts |
| 2–3 | Compliance: YouTube API quota-extension audit, Gemini paid tier, caption vendor contract, legal decision on the audio path | Quota ≥ 25k units/day approved; audio flag decision recorded |
| 3–4 | Quality: Arabic dialect test set (30–50 videos), routing A/B (auto-captions vs Gemini, Deepgram vs gemini-transcribe), LLM-judge sampling | Per-dialect WER report; routing set by data |
| 4–6 | iOS app (URL in, text out, YouTube embed player, consent screen) + web app; App Review preparation (5.2.2/5.2.3/5.1.2 notes) | TestFlight build; review notes drafted |
| 6–8 | Observability dashboards, alerting, beta with real users, cost tuning (flash-lite for text) | p95 latency and cost/video within targets for 2 weeks |

**Total: about 8 weeks to a public beta** with 2 engineers. Weeks 2–3 depend on Google's quota audit turnaround (outside our control).
