# Transcript & Speech-Recognition Providers — Evaluation

Prices and limits were taken from official pricing/docs pages on **2026-12-23** (URLs below).
Anything not confirmed on a primary source is marked **UNVERIFIED**. Measured results come from our own
runs (`docs/EXPERIMENTS.md`, `docs/TEST_RESULTS.md`, `results/benchmark/` scores). 1 USD = 3.6725 AED.

## 1. Caption / transcript retrieval

| Option | Price | Free tier | Works for 3rd-party videos? | Measured reliability | Notes |
|---|---|---|---|---|---|
| YouTube Data API `captions.download` | quota | 10,000 units/day | **No** — 403 unless you can edit the video | n/a | Official, but unusable for our use case |
| YouTube Data API `captions.list` | 50 units/call | 10,000 units/day | **Yes** (lists tracks: language + human/auto) | Never blocked in our tests | We use it to decide routing before any scraping |
| `youtube-transcript-api` (open source) | free | — | Yes (undocumented endpoint) | **Blocked** after bursts on home, mobile, university and datacenter IPs | Library itself recommends rotating residential proxies |
| Supadata | $17/mo for 3,000 credits | 100 credits/mo | Yes | not tested | Native captions 1 credit; **AI transcription fallback 2 credits/min** when no captions |
| SearchAPI.io (youtube_transcripts) | $40/mo for 10k; ~$1/1k at scale | 100 searches | Yes | not tested | Captions only, no AI fallback documented |
| SerpApi (youtube_video_transcript) | $25 for 1k | 250/mo | Yes | not tested | Captions only |
| Apify transcript actors | $1.50–3 per 1k (captions); ASR fallback ~$0.07–0.10/video | $5/mo credit | Yes | not tested | Some actors offer ASR fallback (model unnamed) |

Sources: developers.google.com/youtube/v3/docs/captions/download, …/determine_quota_cost, github.com/jdepoix/youtube-transcript-api,
supadata.ai/pricing, searchapi.io/pricing, serpapi.com/pricing, apify.com/lexiie/youtube-transcript-api.

**Takeaway:** third-party transcript APIs are essentially *managed scraping + proxies*. They move the blocking problem to
a vendor (useful at scale) but carry the same YouTube-ToS exposure.

## 2. Speech recognition (for videos without usable captions)

| Provider / model | $ per audio hour | Free tier | Limits | Timestamps | Arabic | Notes |
|---|---|---|---|---|---|---|
| **Gemini (YouTube URL input)** — gemini-3-flash-preview | ≈ $0.06 input + output tokens (≈ 32 tokens/s at fps 0.1, LOW res) | 20 requests/day **per model** (measured) | Public videos only; free tier 8 h YouTube/day | Generated (validated in code) | Good in our tests (see benchmark) | **No download → compliant path**; feature "in preview" |
| gemini-transcribe-1 (Google STT) | ≈ $0.19 (input $0.0019/min + output $0.0013/min) | Yes | up to 8 h per request; needs audio file | Word-level | Listed: ar-EG (auto-detect) | Dedicated STT model; requires audio acquisition |
| Groq whisper-large-v3 | $0.111 | Yes (≈ 2 h audio/day — UNVERIFIED exact free numbers) | 25 MB (free) per file; 10 s minimum billing | Segment + word | Multilingual | Very fast (1–2 s per short file in our tests) |
| Groq whisper-large-v3-turbo | $0.04 | Yes | same | same | weaker on Arabic (per Whisper docs) | Cheapest |
| Deepgram Nova-3 | $0.258 (mono) | **$200 credit**, no card | 2 GB | Word + utterances | `ar` + 16 regional locales | Normalises orthography (ة→ه, ى→ي); fragmented utterances |
| ElevenLabs Scribe v3 | $0.20 | 4.5 h batch | 5 GB / 15 h | Word | Yes; Scribe v2 among best Arabic in independent benchmark | not tested |
| AssemblyAI STT-3.7 / Universal-2 | $0.21 / $0.15 | $50 credit | 5 GB / 10 h | UNVERIFIED | Yes | not tested |
| OpenAI gpt-transcribe | $0.27 | none | 25 MB | UNVERIFIED | not explicitly listed | whisper-1 / gpt-4o-transcribe **shut down 2027-02-26** |
| Google Chirp 3 (Cloud STT) | $0.96 std / $0.18 dynamic batch | 60 min/mo (V1) | — | — | 19 Arabic locales | |
| AWS Transcribe | $0.36 | 60 min/mo × 12 mo | — | — | ar-AE, ar-SA | |

Independent Arabic benchmark (Sada-ASR paper, arXiv 2611.19512, average WER over 6 Arabic test sets; "indicative"
because the leaderboard changed scoring): Speechmatics 23.5 %, ElevenLabs Scribe v2 24.5 %, Whisper large-v3 36.9 %,
GPT-4o-transcribe 45.0 %. Gemini and Deepgram were not included — which is why we measured them ourselves.

Sources: aistudio.google.com/docs/pricing, …/docs/transcribe, …/docs/video-understanding, console.groq.com/docs/models,
…/rate-limits, deepgram.com/pricing, elevenlabs.io/pricing/api, assemblyai.com/pricing, developers.openai.com/api/docs/pricing,
cloud.google.com/speech-to-text/pricing, aws.amazon.com/transcribe/pricing, arxiv.org/html/2611.19512.

## 3. Our own Arabic benchmark

Script: `benchmark/arabic_wer.py`. Reference = **human Arabic captions**; every system transcribes the same window
(Gemini via YouTube URL with production windowing; the others on the same downloaded audio, deleted afterwards).
Both texts normalised (diacritics, punctuation, أإآ→ا, ة→ه, ى→ي) so spelling conventions are not counted as errors.

| Video (window) | Speech | Ref words | YouTube auto | Gemini (URL) | Groq Whisper-v3 | Deepgram Nova-3 | gemini-transcribe-1 |
|---|---|---|---|---|---|---|---|
| ZXfhxq-0fgE (0–5:47) | MSA narration | 631 | 25.5 % / 18.0 % | 21.4 % / 14.2 % | 39.9 % / 32.0 % | 22.8 % / 14.8 % | **21.2 % / 13.9 %** |
| R78EMM01urw (0–11:08) | Levantine dialect + MSA | 1,247 | 34.0 % / 16.7 % | 36.4 % / 19.8 % | 46.3 % / 29.1 % | 34.5 % / 16.4 % | **33.0 % / 15.9 %** |
| **Word-weighted** | | 1,878 | 31.2 % / 17.2 % | 31.4 % / 17.9 % | 44.1 % / 30.1 % | 30.6 % / 15.8 % | **29.0 % / 15.2 %** |
| Words returned / 1,878 | | | 1,842 | 1,817 | **1,552** | 1,862 | 1,863 |
| Est. $ per audio hour | | | 0 | ≈ 0.15 | 0.11 | 0.26 | 0.19 |

(cells = WER / CER)

**How to read this honestly**
- **Small sample** (2 videos, ~17 min, 1,878 words). The third planned video could not be scored because YouTube
  blocked caption requests from our IP mid-run. Treat it as a ranking signal, not a definitive leaderboard.
- **The references are not strictly verbatim.** Error inspection shows the human captions rewrite dialect as MSA
  (spoken كمان → ايضا, اني → انني, فيها → بها). Systems that transcribe what was actually said are penalised, so the
  absolute WERs (especially for the dialect video) are pessimistic for every system. CER is the fairer number here.
- **Whisper is clearly last** and also *drops content* (17 % fewer words, plus segments removed by our hallucination
  filter). → Try 3 default order changed to **Deepgram first, Whisper second**.
- **gemini-transcribe-1 is best and cheaper than Deepgram**, but it needs the audio file (download) → candidate to add as
  the first Try 3 provider (next step; not yet wired into the pipeline).
- **YouTube auto-Arabic captions did better than we assumed** on these clean TED recordings (≈ Gemini). Our router
  currently treats auto-Arabic as "low" and prefers Gemini. Two clean TED videos are not enough to reverse that (podcasts
  and noisy audio were not benchmarked), but it is an open question for the production design: an A/B on real
  YouSumm-style content could save the Gemini cost for many videos.

## 4. LLMs for translation & summary

| Model | Input $/1M | Output $/1M | Context | Used for |
|---|---|---|---|---|
| gemini-3.6-flash | 0.75 (→1.50 on 2027-01-01) | 3.75 (→7.50) | 1M | text tasks (1st choice) |
| gemini-3.5-flash-lite | 0.30 | 2.50 | 1M | text tasks fallback |
| gemini-3.1-flash-lite | 0.25 | 1.50 | 1M | text tasks fallback |
| Groq openai/gpt-oss-120b | UNVERIFIED (re-check) | UNVERIFIED | 131k | non-Google fallback |
| claude-haiku-5-5 | 0.10 (≤100k) | 0.50 | 1M | alternative considered |

## 5. Recommendation (paid providers)

**For the PoC no purchase is needed:** everything in TEST_RESULTS ran on free tiers and credit (actual spend ≈ $0).
For production at ~500 videos/day (details and monthly cost: [ARCHITECTURE.md](ARCHITECTURE.md) §6):

| Priority | Provider | Why it is needed | Expected benefit | Price |
|---|---|---|---|---|
| **Required** | **Gemini API, paid tier** | The free tier allows 20 requests/day per model (measured) and 8 h of YouTube video/day; production needs about 4,000 video-hours/month | The compliant main ASR path (YouTube URL, no download) plus translation and summary; no length cap on paid | ≈ $0.16/h transcription, ≈ $0.15/h text (measured) |
| Recommended | **Caption vendor** (Supadata) *or* a residential proxy for caption scraping | The free caption endpoint was blocked in bursts on every network we tried | Keeps the cheapest, most accurate path (human captions) working at volume | $17 / 3,000 credits (1 per captioned video) |
| Optional (only if the audio fallback is enabled) | **Deepgram nova-3**, or **gemini-transcribe-1** | Last-resort ASR when Gemini is down or rejects a video | Best measured Arabic WER (gemini-transcribe-1 29.0 %, Deepgram 30.6 %); word timings make timestamps exact | $0.258/h; ≈ $0.19/h |
| Optional (same condition) | **Residential proxy** (Decodo / Bright Data) | Audio download is blocked from datacenter, university, home and mobile IPs | Makes the audio path work at all | $2–4/GB (≈ 53 MB per audio hour → ≈ $0.21/h) |

Not recommended: Groq Whisper as the primary ASR for Arabic (44 % WER, drops 17 % of words). It stays as the free backup.
Sources for the new rows: decodo.com/proxies/residential-proxies/pricing, brightdata.com/pricing/proxy-network/residential-proxies (2026-12-23).
