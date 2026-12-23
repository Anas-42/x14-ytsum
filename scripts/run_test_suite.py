"""Run the PoC test suite on real videos and write docs/TEST_RESULTS.md from the actual results.

Each case is processed fresh (force=True), then requested again to measure cache retrieval.
Usage:
    python scripts/run_test_suite.py                 # all cases
    python scripts/run_test_suite.py --only T1 T5    # selected cases
    python scripts/run_test_suite.py --render        # only rebuild the Markdown from saved results
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ytsum.pipeline import process  # noqa: E402
from ytsum.schema import PipelineError  # noqa: E402

OUT = ROOT / "results" / "test_suite"
DOC = ROOT / "docs" / "TEST_RESULTS.md"
USD_TO_AED = 3.6725

CASES = [
    # id, video, output lang, what it tests, expected outcome[, forced source order]
    ("T1", "RcGyVTAoXEU", "ar", "EN talk, human captions → Arabic output", "captions_manual; EN→AR translation"),
    ("T2", "ZXfhxq-0fgE", "en", "AR explainer, human captions → English output", "captions_manual (high); AR→EN"),
    ("T3", "MOm8GWHuTbI", "ar", "AR documentary 45 min, human captions, same-language output", "captions_manual; no translation"),
    ("T4", "KW9YVRiNAqE", "en", "AR Egyptian podcast 35 min, auto captions only", "auto-AR captions rejected (low) → gemini_video"),
    ("T5", "9hz6WiWEBA4", "ar", "AR lesson 16.6 min, NO captions at all", "captions skipped (no tracks) → gemini_video"),
    ("T6", "GOqEl4ADyVk", "en", "EN interview 1h50, auto captions only (>60 min)", "captions_auto (medium) accepted; long transcript"),
    ("T7", "oRZfDIy_nZE", "en", "AR podcast 1h17, auto captions only (>60 min)", "low captions → gemini_video, ~16 windows"),
    # 2nd fallback: Gemini is excluded from the order to simulate a Gemini outage, so the chain must reach audio ASR.
    ("T8", "9hz6WiWEBA4", "en", "AR lesson, NO captions, Gemini excluded (simulated outage) → 2nd fallback",
     "captions failed → audio_asr (download + Deepgram)", ["captions", "audio_asr"]),
    # Regression: Gulf Arabic, no spoken-language metadata on YouTube. Before the fix Deepgram auto-detected
    # Swedish → 3 real words → false NO_SPEECH. Audio method only, so the download + ASR path is what is tested.
    ("T9", "JTBWXcLXKD8", "en", "AR (Gulf) talk, no language set on YouTube, Audio method only (regression: was false NO_SPEECH)",
     "audio_asr ok; language ar (guessed from title); lines ≤ 10 s", ["audio_asr"]),
    ("E1", "HQOll8Lwvts", "en", "Instrumental piano, no speech", "NO_SPEECH, no summary"),
    ("E2", "AAAAAAAAAAA", "en", "Non-existent / private / removed video", "VIDEO_UNAVAILABLE"),
    ("E3", "jfKfPfyJRdk", "en", "24/7 live stream", "VIDEO_TOO_LONG or LIVE_NOT_SUPPORTED"),
    ("E4", "https://vimeo.com/123456", "en", "Not a YouTube link", "INVALID_URL"),
]


def run_case(cid, video, lang, purpose, expected, order=None) -> dict:
    rec = {"id": cid, "video": video, "lang": lang, "purpose": purpose, "expected": expected, "order": order,
           "run_at": datetime.now().isoformat(timespec="seconds")}
    t0 = time.time()
    try:
        r = process(video, lang, force=True, order=order)
        rec["status"] = "ok"
        rec["first_run_s"] = round(time.time() - t0, 2)
        t1 = time.time()
        r2 = process(video, lang, order=order)
        rec["cached_run_s"] = round(time.time() - t1, 4)
        rec["cache_hit"] = bool(r2.get("cached"))
        segs = r["transcript"]
        words = sum(len(s["text"].split()) for s in segs)
        dur = r["video"].get("duration_s") or 0
        rec.update({
            "title": r["video"].get("title"),
            "duration_min": round(dur / 60, 1),
            "source": r["text_source"]["source"],
            "models": r["text_source"]["model"],
            "transcript_lang": r["text_source"]["language"],
            "quality": r["text_source"]["quality"],
            "chain": " → ".join(f"{a['source']}:{a['status']}" for a in r["source_attempts"]),
            "segments": len(segs),
            "longest_line_s": round(max((s["end"] - s["start"] for s in segs), default=0), 1),
            "evidence": r["text_source"].get("evidence") or {},
            "words_per_min": round(words / (dur / 60), 0) if dur else None,
            "translated": r["translation"] is not None,
            "key_points": len(r["summary"]["key_points"]),
            "summary_model": r["summary"]["model"],
            "timing": r["timing_s"],
            "cost_usd": r["cost"]["estimated_usd_at_paid_list_prices"],
            "unpriced_models": r["cost"]["unpriced_models"],
            "api_calls": r["cost"]["api_calls"],
            "warnings": r["warnings"],
        })
        (OUT / f"{cid}_{r['video']['video_id']}_{lang}.json").write_text(json.dumps(r, ensure_ascii=False, indent=2))
    except PipelineError as e:
        rec.update({"status": "error", "code": e.code.value, "message": e.message, "first_run_s": round(time.time() - t0, 2),
                    "attempts": e.details.get("attempts")})
        t1 = time.time()
        try:
            process(video, lang, order=order)
        except PipelineError as e2:
            rec["repeat_code"] = e2.code.value
        rec["repeat_s"] = round(time.time() - t1, 4)
    except Exception as e:  # record crashes honestly instead of hiding them
        rec.update({"status": "crash", "message": f"{type(e).__name__}: {e}", "first_run_s": round(time.time() - t0, 2)})
    (OUT / f"{cid}.record.json").write_text(json.dumps(rec, ensure_ascii=False, indent=2))
    return rec


def render() -> None:
    recs = []
    for cid, *_ in CASES:
        p = OUT / f"{cid}.record.json"
        if p.exists():
            recs.append(json.loads(p.read_text()))
    ok = [r for r in recs if r["status"] == "ok"]
    L = ["# Test Results", "",
         "Generated by `scripts/run_test_suite.py` from real runs (no hand-edited numbers).",
         "Costs are **estimates at paid list prices** computed from actual token/audio usage; "
         f"1 USD = {USD_TO_AED} AED. Identified limitations: see [LIMITATIONS.md](LIMITATIONS.md).", "",
         "## Transcript / summary cases", "",
         "| ID | Video | Len (min) | Out | Fallback chain | Source used | Quality | Words/min | Longest line (s) | Key pts | 1st run (s) | Cached (s) | Est. cost |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in ok:
        L.append(f"| {r['id']} | [{r['video']}](https://youtu.be/{r['video']}) {r['purpose']} | {r['duration_min']} | {r['lang']} | " +
                 (f"*forced order {','.join(r['order'])}:* " if r.get('order') else "") + f"{r['chain']} | `{r['source']}`" + (f" ({r['models']})" if r['models'] else "") + f" | {r['quality']} | {r['words_per_min']} | {r.get('longest_line_s', '')} | {r['key_points']} | "
                 f"{r['first_run_s']} | {r['cached_run_s']} | ${r['cost_usd']:.4f} ({r['cost_usd'] * USD_TO_AED:.3f} AED) |")
    if ok:
        total = sum(r["cost_usd"] for r in ok)
        mins = sum(r["duration_min"] for r in ok)
        L += ["", f"**Total:** {len(ok)} videos, {mins:.1f} min of video, est. ${total:.4f} ({total * USD_TO_AED:.3f} AED) "
              f"→ ${total / mins * 60:.4f} per hour of video on average." if mins else ""]
    L += ["", "## Error-handling cases", "", "| ID | Input | Purpose | Expected | Result | 1st (s) | Repeat (s) |", "|---|---|---|---|---|---|---|"]
    for r in recs:
        if r["status"] != "ok":
            res = r.get("code") or r["status"]
            L.append(f"| {r['id']} | `{r['video']}` | {r['purpose']} | {r['expected']} | **{res}**: {r.get('message', '')[:90]} | "
                     f"{r['first_run_s']} | {r.get('repeat_s', '')} |")
    L += ["", "## Stage timings (seconds)", "", "| ID | Pre-flight | Transcript | Translation | Summary | Total |", "|---|---|---|---|---|---|"]
    for r in ok:
        t = r["timing"]
        L.append(f"| {r['id']} | {t.get('preflight')} | {t.get('transcript')} | {t.get('translation')} | {t.get('summary')} | {t.get('total')} |")
    ev_rows = [r for r in ok if r.get("evidence", {}).get("downloaded_bytes")]
    if ev_rows:
        L += ["", "## Audio evidence (proof the audio was downloaded and transcribed)", "",
              "| ID | Downloaded | Download (s) | Audio length (s) | Video length (s) | ASR chunks / provider | ASR seconds billed |",
              "|---|---|---|---|---|---|---|"]
        for r in ev_rows:
            e = r["evidence"]
            L.append(f"| {r['id']} | {e['downloaded_bytes'] / 1048576:.1f} MB ({e['downloaded_file']}) | {e['download_seconds']} | "
                     f"{e['downloaded_audio_seconds']} | {e['video_duration_seconds']} | {e['chunks']} × {', '.join(sorted(set(e['asr_providers_per_chunk'])))} | "
                     f"{e['asr_audio_seconds_billed']} |")
        L += ["", "Audio files are deleted immediately after transcription."]
    L += ["", "## Warnings per case", ""]
    for r in ok:
        if r["warnings"]:
            L.append(f"**{r['id']}**")
            L += [f"- {w}" for w in r["warnings"]]
            L.append("")
    DOC.write_text("\n".join(L) + "\n")
    print(f"wrote {DOC}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--render", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    OUT.mkdir(parents=True, exist_ok=True)
    if not a.render:
        for case in CASES:
            if a.only and case[0] not in a.only:
                continue
            print(f"--- {case[0]} {case[1]} ({case[3]})", flush=True)
            rec = run_case(*case)
            print(f"    {rec['status']} {rec.get('code', '')} {rec.get('chain', '')} "
                  f"time={rec.get('first_run_s')}s cached={rec.get('cached_run_s', rec.get('repeat_s'))}s "
                  f"cost=${rec.get('cost_usd', 0):.4f}", flush=True)
    render()


if __name__ == "__main__":
    main()
