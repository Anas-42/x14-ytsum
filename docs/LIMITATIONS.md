# Identified Limitations

What does not work perfectly yet, what we observed, what the PoC already does about it, and what production would need.
Evidence references: [EXPERIMENTS.md](EXPERIMENTS.md) (§ letters), [TEST_RESULTS.md](TEST_RESULTS.md) (case IDs), [PROVIDERS.md](PROVIDERS.md).

## 1. YouTube blocks unofficial access (captions scraping + audio download)

| | |
|---|---|
| **Observed** | Caption scraping (`RequestBlocked` / `IpBlocked`) and audio download ("Sign in to confirm you're not a bot") were blocked on **4 networks in one day**: home broadband, phone hotspot, university Wi-Fi and a datacenter VPN (§A, §E, §F, §G). A PO-token provider did not help, because the block is based on IP reputation (§G). Blocks came and went: a reconnected hotspot with a new IP worked again (§H). |
| **PoC handling** | Official `captions.list` (never blocked) is checked first, and scraping is **skipped** when no tracks exist. The pipeline falls back automatically, and Gemini reads the public URL with no download, which was the only path that was never blocked. Every failed attempt is recorded with its reason. Live tests report a block as *skipped (environment)*, not as a code failure. |
| **Production** | Do not depend on scraping. Use Gemini URL input as the main ASR path, a paid residential proxy pool only for the audio path, and a circuit breaker per path. See [ARCHITECTURE.md](ARCHITECTURE.md). |

## 2. Audio download conflicts with YouTube's Terms of Service

| | |
|---|---|
| **PoC handling** | Audio is the last resort. Every result from it carries a warning, the audio is deleted right after use, and it can be switched off with `ALLOW_AUDIO_DOWNLOAD=false`. |
| **Production** | Keep it disabled by default or limit it to content where we have rights. This is a legal decision (see ARCHITECTURE.md → risks). |

## 3. Arabic transcription accuracy is moderate (~30 % WER)

| | |
|---|---|
| **Observed** | Word-weighted WER/CER on Arabic: gemini-transcribe-1 29.0/15.2 · Deepgram 30.6/15.8 · YouTube auto-captions 31.2/17.2 · Gemini URL 31.4/17.9 · Whisper-v3 44.1/30.1 (§I). The reference captions rewrite dialect as Modern Standard Arabic, so the absolute WER is **pessimistic**. The ranking is the useful part. Only 2 reference videos were available, so this is indicative only. |
| **PoC handling** | Arabic auto-captions are rated *low* quality and only kept as a backup. Deepgram is tried before Whisper (Whisper drops content). The summary is written from the original-language transcript. |
| **Production** | Build a larger Gulf/Egyptian/Levantine test set with verbatim references and re-run the benchmark per dialect. |

## 4. Wrong language detection when the video has no language set

| | |
|---|---|
| **Observed** | JTBWXcLXKD8 (Gulf Arabic, no spoken-language metadata on YouTube): Deepgram's auto-detection chose **Swedish** and returned ~10 garbage words, so the speech gate reported a false `NO_SPEECH`. YouTube language labels are also often wrong in the other direction (Arabic videos labelled `en-US`, §A). |
| **PoC handling (fixed)** | Arabic is guessed from the title's script when metadata is missing (shown as a note in the result). If Deepgram detects a language outside AR/EN, it is re-run as AR and EN and the result with the most words is kept (the extra calls are counted in the cost). A forced single-method failure is cached separately, so it cannot block the normal chain. Regression test: **T9** + unit tests. |
| **Remaining** | The title guess assumes Arabic script means Arabic, so a Persian or Urdu video would be treated as Arabic. English is not guessed from Latin script. |

## 5. Gemini sometimes silently skips part of a video

| | |
|---|---|
| **Observed** | 9hz6WiWEBA4: Gemini transcribed 0:00–5:42 and then jumped to 15:02 with no error; repeated runs gave different results (§D). R78EMM01urw: skipped 3:25–11:08 (§I). |
| **PoC handling** | Long videos are read in 5-minute windows. Gaps are detected, re-requested and refilled, and every refill is reported as a warning (see T5/T7 warnings). |
| **Remaining** | A gap that also fails on refill is left as a gap, and a warning is shown. |

## 6. Some timestamps are estimates

| | |
|---|---|
| **Observed** | Engines only give a time for the start of each line. Deepgram produced lines up to **57 s** long, so a key point could point up to a minute early. |
| **PoC handling (fixed)** | Every line is now at most 10 s. For **audio** the lines are rebuilt from per-word timings, so times are exact. For **captions/Gemini** an over-long line is split at word boundaries, and its internal times are **estimated from text length** (≈ ±2 s). The result says when this happened. Key-point times come from the cited lines in code, never from the model. |

## 7. Provider limits and preview models

| | |
|---|---|
| **Observed** | Gemini free tier: **20 requests/day per model** (§D). Frequent 503 "high demand" errors. The best video model (`gemini-3-flash-preview`) is a *preview* model. |
| **PoC handling** | Automatic model rotation, a daily-quota circuit breaker, a client-side rate limiter, and retries that respect the server's retry delay. |
| **Production** | Paid tier with provisioned quota, a pinned stable model version, and an alert when the rotation fires. |

## 8. Summary faithfulness is constrained but not independently verified

The model must cite transcript line numbers for every key point, and the code validates the citations, the count (4–8), the order and the output language (with one retry). The *content* of a summary is not scored automatically against the transcript yet. Production should add an LLM-judge or entailment check on a sample.

## 9. Costs are estimates

All costs are calculated from **measured usage × published list prices** on 2026-12-23 (PROVIDERS.md). Actual spend in this PoC was $0 or close to it (free tiers and credit). Prices change, so `cost.py` holds the price table in one place.

## 10. PoC-scope simplifications

- **Demo web server:** processes one request at a time (`ThreadingHTTPServer` + a lock) and binds to localhost only. It is not a production server.
- **Cache:** one local SQLite file, with no expiry for successful results.
- **Video limits:** live streams and premieres are refused (`LIVE_NOT_SUPPORTED`), and videos over 4 h are refused as a cost guard (`VIDEO_TOO_LONG`).
- **Video access:** age-restricted videos get a pre-flight warning and may fail on every path, because sign-in is never used. Members-only videos are reported as unavailable.
- **Transcript content:** there is no speaker labelling (diarization). Music and song lyrics may pass the speech gate as "speech".
- **Translation quality:** not measured with a metric; it was only checked by hand on the test videos.
