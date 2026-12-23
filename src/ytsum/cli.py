"""Command line: python -m ytsum <youtube-url> --lang ar|en [--force] [--sources ...] [--out results]"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import cache
from .pipeline import process
from .schema import PipelineError
from .summarize import fmt_ts


def render_markdown(r: dict) -> str:
    v, src, s, c, t = r["video"], r["text_source"], r["summary"], r["cost"], r["timing_s"]
    rtl = r["target_language"] == "ar"
    L = [f"# {v.get('title') or v['video_id']}", "",
         f"- **Video:** {v['url']}  ({(v.get('duration_s') or 0) / 60:.1f} min, channel: {v.get('channel')})",
         f"- **Output language:** {r['target_language']}",
         f"- **Text source:** `{src['source']}` (model: {src['model']}, language: {src['language']}, quality: {src['quality']})",
         f"- **Processing time:** {t.get('total', '?')} s " + ("(served from cache)" if r.get("cached") else ""),
         f"- **Estimated cost (paid list prices):** ${c['estimated_usd_at_paid_list_prices']:.4f}" + " (estimate from measured usage; free-tier calls cost $0)",
         "", "## Fallback chain", "", "| Source | Status | Reason | Time (s) |", "|---|---|---|---|"]
    for a in r["source_attempts"]:
        L.append(f"| {a['source']} | {a['status']} | {(a.get('reason') or '').replace('|', '/')} | {a.get('elapsed_s', '')} |")
    L += ["", "## Summary", ""]
    if rtl:
        L.append('<div dir="rtl">')
    L += [s["summary"], "", "### Key points", ""]
    for p in s["key_points"]:
        L.append(f"- [{p['timestamp']}]({p['url']}) {p['point']}")
    if rtl:
        L.append("</div>")
    if r["warnings"]:
        L += ["", "## Warnings", ""] + [f"- {w}" for w in r["warnings"]]
    L += ["", "## Transcript" + (" + translation" if r["translation"] else ""), ""]
    tr = (r["translation"] or {}).get("segments")
    for i, seg in enumerate(r["transcript"]):
        line = f"- **{fmt_ts(seg['start'])}** {seg['text']}"
        if tr:
            line += f"  \n  ↳ {tr[i]['text']}"
        L.append(line)
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ytsum", description="YouTube → transcript, translation and timestamped summary")
    ap.add_argument("url", nargs="?", help="YouTube URL or video ID")
    ap.add_argument("--lang", default="en", choices=["en", "ar"], help="output language (default: en)")
    ap.add_argument("--force", action="store_true", help="ignore cache and reprocess")
    ap.add_argument("--sources", help="comma-separated source order, e.g. captions,gemini_video,audio_asr")
    ap.add_argument("--out", default="results", help="folder for JSON + Markdown output (default: results/)")
    ap.add_argument("--clear-cache", action="store_true", help="delete all cached results and exit")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "google_genai", "google_genai.models"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    if a.clear_cache:
        cache.clear()
        print("Cache cleared.")
        return 0
    if not a.url:
        ap.error("url is required")

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    try:
        r = process(a.url, a.lang, force=a.force, order=a.sources.split(",") if a.sources else None)
    except PipelineError as e:
        err = {"error": e.to_dict()}
        print(f"\n❌ {e.code.value}: {e.message}")
        for att in e.details.get("attempts", []):
            print(f"   - {att['source']}: {att['status']} — {att.get('reason')}")
        (out / "last_error.json").write_text(json.dumps(err, ensure_ascii=False, indent=2))
        return 2

    vid = r["video"]["video_id"]
    base = out / f"{vid}_{a.lang}"
    base.with_suffix(".json").write_text(json.dumps(r, ensure_ascii=False, indent=2))
    base.with_suffix(".md").write_text(render_markdown(r))

    s, src, t, c = r["summary"], r["text_source"], r["timing_s"], r["cost"]
    print(f"\n✅ {r['video'].get('title')}")
    print(f"   source: {src['source']} ({src['model']}), quality={src['quality']}, language={src['language']}"
          + ("   [CACHED]" if r.get("cached") else ""))
    print("   fallback: " + " → ".join(f"{x['source']}:{x['status']}" for x in r["source_attempts"]))
    print(f"\n{s['summary']}\n")
    for p in s["key_points"]:
        print(f"   [{p['timestamp']}] {p['point']}")
    shown_t = t.get("this_request_total", t.get("total"))
    print(f"\n   time: {shown_t}s | est. cost: ${c['estimated_usd_at_paid_list_prices']:.4f} (at paid list prices)")
    if r["warnings"]:
        print(f"   warnings: {len(r['warnings'])} (see report)")
    print(f"   saved: {base}.json, {base}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
