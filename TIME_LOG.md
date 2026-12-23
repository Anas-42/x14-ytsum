# Time Log

Actual time spent on the assignment (breaks excluded).

| Date | Time | Activity | Time spent |
|---|---|---|---|
| 2026-12-23 | 00:45 – 02:15 | Read the assignment brief in detail; first research: YouSumm's public behaviour, YouTube Data API caption limits (captions.download does not work for third-party videos), speech-recognition options for Arabic | 1:30 |
| 2026-12-23 | 11:40 – 12:10 | Research & strategy: compared ~12 transcript and speech-recognition providers (pricing, limits, Arabic support); reviewed YouTube Terms of Service and API Developer Policies; chose the fallback order | 0:30 |
| 2026-12-23 | 12:10 – 13:00 | Feasibility experiments A–C: caption retrieval, Gemini reading a YouTube URL, clipping and low-frame-rate cost tests; API keys setup | 0:50 |
| 2026-12-23 | 13:00 – 16:00 | Built the pipeline: pre-flight checks; captions source (official captions.list before any scraping); Gemini source with 5-min windows and silent-gap detection/refill; fallback manager and no-speech gate; grounded translation and summary (key points must cite transcript lines); cache, cost tracking, CLI; unit tests. Investigated YouTube blocking on home, mobile, university and datacenter networks | 3:00 |
| 2026-12-23 | 16:00 – 17:10 | Audio download + speech-recognition fallback (Deepgram, Whisper); Arabic accuracy benchmark of 5 systems against human captions; real-video test suite; first web demo | 1:10 |
| 2026-12-23 | 19:40 – 20:45 | Web UI redesign; recorded real proof of the 2nd fallback; transcript-method switch; diagnosed and fixed two bugs found in testing: Gulf Arabic detected as Swedish (false NO_SPEECH) and 57-second transcript lines (imprecise timestamps) | 1:05 |
| 2026-12-23 | 20:45 – 21:45 | Audio download evidence; README, limitations, paid-provider recommendation; full fresh test-suite run (9 videos + 4 error cases); architecture document for 500 videos/day (cost model, YouSumm evidence, App Store and YouTube policy review); packaging | 1:00 |
| 2026-12-23 | spread over the day | Manual review & testing: running the demo on my own videos, checking transcripts, translations, summaries and timestamps against the videos, reviewing all documents before submission | 2:09 |
| | | **Total** | **11 h 14 min** |

Development was AI-assisted (Claude Code) for coding, research and documentation; all design decisions, test runs and results were reviewed by me.
