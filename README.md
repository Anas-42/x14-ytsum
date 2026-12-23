# ytsum: YouTube transcript, translation & timestamped summary (PoC)

Paste a YouTube link, choose **English or Arabic** output, and get:

- the **text source** that was used (human captions, YouTube auto-captions, Gemini reading the video, or audio speech recognition)
- a **timestamped transcript** (every line ≤ 10 s)
- a **translation** into the chosen language
- a **summary**: a short paragraph plus 4–8 **key points with timestamps**
- **processing time** and **estimated cost** for each run

Fallbacks are automatic. After a pre-flight check (step 0), the tool tries **step 1 captions → step 2 Gemini (YouTube URL) → step 3 audio download + speech recognition**. It records which steps were tried, why each one failed or was rejected, and which one was used. If no real speech can be found, it returns a clear error and does **not** make up a summary.

| Document | What it contains |
|---|---|
| [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) | Real test runs on 9 videos and 4 error cases: fallback chains, time, cost, cache speed, audio evidence |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Known limitations and the workarounds in place |
| [docs/PROVIDERS.md](docs/PROVIDERS.md) | Transcript and speech-recognition providers: prices, limits, recommendation, Arabic accuracy benchmark |
| [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) | Feasibility experiments behind the design decisions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (also [.docx](docs/ARCHITECTURE.docx)) | Plan for running this at 500 videos/day (Task 2), 4 pages; full version in [ARCHITECTURE_DETAILED.md](docs/ARCHITECTURE_DETAILED.md) |
| [TIME_LOG.docx](TIME_LOG.docx) | Time log by activity |

**Actual time spent: 11 h 14 min** (breakdown in TIME_LOG.docx).

### Demo video

[![Watch the demo video](docs/demo-thumb.png)](docs/demo.mp4)

[docs/demo.mp4](docs/demo.mp4) (2 min 49 s, no sound, captioned). It shows a real run on an Arabic video without captions (automatic fallback to Gemini), key points that jump the video, the searchable transcript, the fallback chain with time and cost per stage, cached examples, a 1 h 17 min video, and the no-speech error.

| Fallback chain, time and cost per stage | No speech: clear error, no made-up summary |
|---|---|
| ![Fallback chain](docs/screenshot-fallback-chain.png) | ![No speech found](docs/screenshot-no-speech.png) |

### Try it in 1 minute (web demo)

```bash
git clone [TODO: repo URL] ytsum && cd ytsum
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env              # then set GEMINI_API_KEY=... in .env (free key: https://aistudio.google.com/apikey)
python -m ytsum.web               # opens http://127.0.0.1:8000 in your browser
```

Then, in the browser:

1. Click an example under **Try an example**, or paste any YouTube link.
2. Choose **English** or **العربية** and press **Summarize**.
3. You get the summary, key points with timestamps (click one to jump the video), the full transcript and translation, the **text source** used, the **processing time** and the **estimated cost**.
4. Open **"How this result was produced"** to see the fallback chain: which steps were tried and why.

No command line is needed after this. To force one method (Captions, Gemini or Audio) instead of the automatic chain, use **Transcript method**.

![Web demo: summary with timestamped key points, source, time and cost](docs/web-demo.png)

Prefer the command line? `python -m ytsum "https://youtu.be/ZXfhxq-0fgE" --lang en` prints the same result (see section 2).

### Results at a glance

From [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) (real runs; costs are estimates at paid list prices).

| ID | Language | Captions | Source used | Time (s) | Est. cost |
|---|---|---|---|---|---|
| T1 | English → Arabic output | human | `captions_manual` | 31.9 | $0.0426 |
| T2 | Arabic → English output | human | `captions_manual` | 18.2 | $0.0147 |
| T3 | Arabic (45 min) | human | `captions_manual` | 14.0 | $0.0163 |
| T4 | Arabic, Egyptian (35 min) | auto only (rejected) | `gemini_video` | 50.7 | $0.1675 |
| T5 | Arabic | none | `gemini_video` | 29.5 | $0.0640 |
| T6 | English, **1 h 50 min (> 60 min)** | auto only | `captions_auto` | 10.0 | $0.0594 |
| T7 | Arabic, **1 h 17 min (> 60 min)** | auto only (rejected) | `gemini_video` | 86.2 | $0.3711 |
| T8 | Arabic (Gemini excluded to test step 3) | none | `audio_asr` (Deepgram) | 60.4 | $0.1192 |
| T9 | Arabic, Gulf (audio method forced) | not checked (audio forced) | `audio_asr` (Deepgram) | 49.9 | $0.0702 |

Total: 9 videos, 332.5 min of video, est. $0.93 (≈ $0.17 per video hour). Repeat requests are served from cache in under 0.01 s. The 4 error cases (no speech, unavailable, live/too long, invalid URL) are in the same file.

### Assumptions and incomplete functionality

- **YouTube blocking:** caption scraping and audio download were blocked on several networks during testing. Live tests are skipped when that happens. Production would need a caption vendor or a proxy.
- **Audio download conflicts with YouTube's Terms of Service.** It is in the PoC for demo and benchmarking only.
- **Arabic accuracy is about 30 % WER** on a small sample (2 videos, 1,878 words). The reference captions rewrite dialect as Modern Standard Arabic, so the numbers are a ranking, not absolute quality.
- **Timestamps inside split lines are estimated**, but only for caption and Gemini lines longer than 10 s. Summary faithfulness is checked by validation rules, not scored independently.
- **Costs are estimates** from token and audio usage at list prices. Storage is SQLite with a single process: this is a PoC, not production-ready.

Details: [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

---

## 1. Setup

**Requirements:** Python ≥ 3.11 and **ffmpeg** on your PATH (used by the audio fallback). Developed and tested on macOS (Apple Silicon, Python 3.13) only.

| OS | Install ffmpeg |
|---|---|
| macOS | `brew install ffmpeg` |
| Linux (Debian/Ubuntu) | `sudo apt install ffmpeg` |
| Windows | `winget install Gyan.FFmpeg` or `choco install ffmpeg` |

```bash
git clone [TODO: repo URL] ytsum && cd ytsum
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env        # then add your keys (see below)
```

### API keys (`.env`, never committed)

| Key | Used for | Needed? | Free tier |
|---|---|---|---|
| `GEMINI_API_KEY` | Gemini video transcription (step 2), translation, summary | **Required** | Yes ([Google AI Studio](https://aistudio.google.com/apikey)) |
| `YOUTUBE_API_KEY` | Pre-flight (step 0): title, duration, privacy, live status, caption availability where the API reports it | Recommended (falls back to oEmbed without it) | Yes (YouTube Data API v3, 10,000 units/day) |
| `DEEPGRAM_API_KEY` | Speech recognition (step 3, first choice) | For the audio fallback | $200 free credit |
| `GROQ_API_KEY` | Whisper large-v3 speech recognition (step 3, backup) | For the audio fallback | Yes |
| `YOUTUBE_PROXY` | Optional proxy for YouTube requests only | Optional | – |

Free tiers are enough to run the PoC and the test suite. Long videos use many 5-minute Gemini windows and may hit free-tier rate limits (see `GEMINI_MAX_RPM`). Production needs the Gemini paid tier.

**Paid providers (production):**
- The **Gemini paid tier is required**.
- A **caption vendor** (e.g. Supadata), **Deepgram** and a **residential proxy** are optional, and only needed for the caption-vendor and audio paths.

Prices and reasons are in [docs/PROVIDERS.md](docs/PROVIDERS.md).

---

## 2. Run it

### Web demo (recommended for a quick look)

```bash
python -m ytsum.web            # opens http://127.0.0.1:8000
```

- Paste a link, choose the summary language, and press **Summarize**. Example links are provided.
- **Transcript method**: **Auto** runs the normal fallback chain. **Captions**, **Gemini** or **Audio** forces a single method with no fallback, so you can see what each one does on its own. Results from forced runs are cached separately from Auto results.
- Click any key point or transcript line to jump the video to that moment.
- The **"How this result was produced"** panel shows the fallback chain, time and cost per stage, and, for audio runs, **evidence** that the audio was really downloaded and transcribed (file size, audio length vs. video length, provider, seconds billed).
- The interface works in English and Arabic (RTL) and in light and dark mode. You can share a run as a link: `?url=<youtube link>&lang=ar[&method=audio_asr]`.

### Command line

```bash
python -m ytsum "https://youtu.be/ZXfhxq-0fgE" --lang en
python -m ytsum "https://youtu.be/ZXfhxq-0fgE" --lang ar --force            # ignore cache
python -m ytsum "https://youtu.be/9hz6WiWEBA4" --sources captions,audio_asr  # custom fallback order
python -m ytsum --clear-cache
```

Each run prints the source used, the fallback chain, the summary and key points, time and cost. It also saves `results/<id>_<lang>.json` (full result) and `.md` (a readable report with clickable timestamps).

### Tests

```bash
pytest                      # all tests (live tests call real APIs; skipped if YouTube blocks your network)
pytest -m "not live"        # offline only: no keys or network needed
python scripts/run_test_suite.py            # re-run the real-video test suite → docs/TEST_RESULTS.md
python scripts/run_test_suite.py --only T9  # one case
```

The offline suite was checked on a clean clone with no `.env`, no keys and network access blocked: 126 passed. One test uses ffmpeg and is skipped if ffmpeg is not installed.

---

## 3. How it works

```
URL ─► step 0  pre-flight (YouTube Data API: exists? private? live? too long? caption availability where reported)
     ─► cache hit? ──yes──► return instantly
     ─► transcript, with automatic fallback:
          step 1  captions       human captions accepted; Arabic auto-captions treated as low quality (kept only as a backup)
          step 2  gemini_video   Gemini reads the public YouTube URL in 5-min windows; silent gaps detected and refilled
          step 3  audio_asr      yt-dlp audio → ffmpeg → Deepgram nova-3 (→ Groq Whisper) in 10-min chunks
     ─► speech gate: too few real words → NO_SPEECH error (no summary)
     ─► lines capped at 10 s (exact word timings for audio; estimated split for long caption/Gemini lines)
     ─► translation line by line, timestamps preserved
     ─► summary: the model must cite transcript line numbers; timestamps come from those lines in code, not from the model
     ─► cache (SQLite): transcript per video, result per video + language (+ forced method)
```

| Error code | When |
|---|---|
| `INVALID_URL` | not a YouTube video link |
| `VIDEO_UNAVAILABLE` | private, removed or non-existent |
| `LIVE_NOT_SUPPORTED` / `VIDEO_TOO_LONG` | live stream or premiere / longer than the 4 h cost guard |
| `NO_SPEECH` | music, silence, or no usable speech; **no summary is generated** |
| `ALL_SOURCES_FAILED` | every source failed; the reason for each attempt is included |
| `SUMMARY_FAILED` | the model's output failed validation twice |
| `CONFIG_ERROR` | missing key or invalid setting |

Definitive errors (unavailable, no speech, too long) are cached for a limited time. Temporary failures are never cached.

**Settings** (environment variables):
- `SOURCE_ORDER` (default `captions,gemini_video,audio_asr`)
- `ALLOW_AUDIO_DOWNLOAD` (default `true`: on in the PoC for demo and benchmarking, off in the production design)
- `ASR_PROVIDERS`
- `MAX_SEGMENT_S` (default 10)
- `YTSUM_CACHE_PATH`
- `GEMINI_MAX_RPM` (default 10)
- `MAX_PARALLEL_WINDOWS` (default 3)

### Project layout

```
src/ytsum/
  youtube.py          URL parsing + pre-flight check
  sources/            captions.py · gemini_video.py · audio_asr.py  (the three transcript sources)
  pipeline.py         fallback manager + full run + caching
  speech_gate.py      "is there real speech?" check
  segments.py         10-second line cap
  translate.py        line-by-line translation
  summarize.py        grounded summary + key points
  cost.py · cache.py · config.py · schema.py
  cli.py · web.py · static/   command line and web demo
tests/                unit tests (fake sources/APIs) + live tests (marked `live`)
scripts/run_test_suite.py     real-video test suite → docs/TEST_RESULTS.md
benchmark/arabic_wer.py       Arabic word-error-rate benchmark across speech-recognition systems
```

---

## 4. Compliance note

The **audio fallback (step 3) downloads YouTube audio**, which conflicts with the YouTube Terms of Service. In this PoC it is **on by default** (`ALLOW_AUDIO_DOWNLOAD=true`) for demo and benchmarking, as the last resort. In the production design it is **off by default** until a legal review. Every transcript it produces carries a warning, and the audio file is deleted right after transcription. Turn it off with `ALLOW_AUDIO_DOWNLOAD=false`. Production options are discussed in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

No API keys or credentials are included in this repository.

Proof of concept for a technical assessment; not production-ready.
