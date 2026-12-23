# ytsum: YouTube transcript, translation & timestamped summary (PoC)

Paste a YouTube link, choose **English or Arabic** output, and get:

- the **text source** that was used (human captions, YouTube auto-captions, Gemini reading the video, or audio speech recognition)
- a **timestamped transcript** (every line ≤ 10 s)
- a **translation** into the chosen language
- a **summary**: a short paragraph plus 4–8 **key points with timestamps**
- **processing time** and **estimated cost** for each run

Fallbacks are automatic. The tool tries **captions → Gemini (YouTube URL) → audio download + speech recognition** and records which steps were tried, why each one failed or was rejected, and which one was used. If no real speech can be found, it returns a clear error and does **not** make up a summary.

| Document | What it contains |
|---|---|
| [docs/TEST_RESULTS.md](docs/TEST_RESULTS.md) | Real test runs on 9 videos and 4 error cases: fallback chains, time, cost, cache speed, audio evidence |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Known limitations and the workarounds in place |
| [docs/PROVIDERS.md](docs/PROVIDERS.md) | Transcript and speech-recognition providers: prices, limits, recommendation, Arabic accuracy benchmark |
| [docs/EXPERIMENTS.md](docs/EXPERIMENTS.md) | Feasibility experiments behind the design decisions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (also [.docx](docs/ARCHITECTURE.docx)) | Plan for running this at 500 videos/day (Task 2), 4 pages; full version in [ARCHITECTURE_DETAILED.md](docs/ARCHITECTURE_DETAILED.md) |
| [TIME_LOG.docx](TIME_LOG.docx) | Actual time spent (11 h 14 min) |

---

## 1. Setup

**Requirements:** Python ≥ 3.11 (developed on 3.13, macOS/Apple Silicon) and **ffmpeg** on your PATH. ffmpeg is used by the audio fallback; on macOS run `brew install ffmpeg`.

```bash
git clone <this repo> && cd ytsum
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env        # then add your keys (see below)
```

### API keys (`.env`, never committed)

| Key | Used for | Needed? | Free tier |
|---|---|---|---|
| `GEMINI_API_KEY` | Gemini video transcription (fallback 1), translation, summary | **Required** | Yes ([Google AI Studio](https://aistudio.google.com/apikey)) |
| `YOUTUBE_API_KEY` | Pre-flight check: title, duration, privacy, live status, whether captions exist | Recommended (falls back to oEmbed without it) | Yes (YouTube Data API v3, 10,000 units/day) |
| `DEEPGRAM_API_KEY` | Speech recognition (fallback 2, first choice) | For the audio fallback | $200 free credit |
| `GROQ_API_KEY` | Whisper large-v3 speech recognition (fallback 2, backup) | For the audio fallback | Yes |
| `YOUTUBE_PROXY` | Optional proxy for YouTube requests only | Optional | – |

Free tiers are enough to run everything. See [docs/PROVIDERS.md](docs/PROVIDERS.md) for which paid plans are recommended for production and why.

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

---

## 3. How it works

```
URL ─► pre-flight (YouTube Data API: exists? private? live? too long? captions?)
     ─► cache hit? ──yes──► return instantly
     ─► transcript, with automatic fallback:
          1. captions        human captions accepted; Arabic auto-captions treated as low quality (kept only as a backup)
          2. gemini_video    Gemini reads the public YouTube URL in 5-min windows; silent gaps detected and refilled
          3. audio_asr       yt-dlp audio → ffmpeg → Deepgram nova-3 (→ Groq Whisper) in 10-min chunks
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

**Settings** (environment variables): `SOURCE_ORDER` (default `captions,gemini_video,audio_asr`), `ASR_PROVIDERS`, `MAX_SEGMENT_S` (default 10), `ALLOW_AUDIO_DOWNLOAD`, `YTSUM_CACHE_PATH`, `GEMINI_MAX_RPM`, `MAX_PARALLEL_WINDOWS`.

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

The **audio fallback downloads YouTube audio**, which conflicts with the YouTube Terms of Service. It is included in this PoC as the last resort and for benchmarking. Every transcript it produces carries a warning, and the audio file is deleted right after transcription. It can be turned off with `ALLOW_AUDIO_DOWNLOAD=false`. Production options are discussed in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

No API keys or credentials are included in this repository.
