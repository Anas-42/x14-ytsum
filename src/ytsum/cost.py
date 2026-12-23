"""Estimated cost per run, computed from REAL usage (tokens / audio seconds) × list prices.

Reports what a run costs (or would cost) on
paid tiers, which is what matters for production planning. Prices: official pricing pages
fetched 2026-12-23 (see docs/PROVIDERS.md). `None` = price not verified → reported as unknown,
never guessed.
"""

from __future__ import annotations

PRICES_AS_OF = "2026-12-23"

# Gemini: USD per 1M tokens. "in" may be split by modality; thinking tokens bill as output.
GEMINI = {
    "gemini-3-flash-preview": {"in": {"TEXT": 0.50, "VIDEO": 0.50, "IMAGE": 0.50, "AUDIO": 1.00}, "out": 3.00},
    "gemini-3.6-flash": {"in": {"*": 0.75}, "out": 3.75},  # rises to 1.50 / 7.50 on 2027-01-01
    "gemini-3.8-flash": {"in": {"*": 0.75}, "out": 3.75},  # rises to 1.50 / 7.50 on 2027-01-01
    "gemini-3.5-flash-lite": {"in": {"*": 0.30}, "out": 2.50},
    "gemini-3.1-flash-lite": {"in": {"TEXT": 0.25, "VIDEO": 0.25, "IMAGE": 0.25, "AUDIO": 0.50}, "out": 1.50},
    "gemini-3.7-flash": None,  # not verified
    "gemini-3.5-flash": None,  # not verified
}
# Groq LLMs: USD per 1M tokens (to re-verify before submission)
GROQ_LLM = {"openai/gpt-oss-120b": None, "openai/gpt-oss-20b": None}
# Speech-to-text: USD per audio hour
ASR_PER_HOUR = {
    ("groq", "whisper-large-v3"): 0.111,
    ("groq", "whisper-large-v3-turbo"): 0.04,
    ("deepgram", "nova-3"): 0.258,  # pre-recorded, mono
    ("google", "gemini-transcribe-1"): 0.19,  # Google's blended estimate ($0.0032/min)
}
GROQ_MIN_BILLED_S = 10  # Groq bills a minimum of 10 s per transcription request


def _gemini_cost(u: dict) -> float | None:
    p = GEMINI.get(u["model"])
    if not p:
        return None
    mods = u.get("input_modalities") or {"TEXT": u.get("input_tokens", 0)}
    cost_in = sum(n * p["in"].get(m, p["in"].get("*", p["in"].get("TEXT", 0))) for m, n in mods.items())
    cost_out = (u.get("output_tokens", 0) + u.get("thinking_tokens", 0)) * p["out"]
    return (cost_in + cost_out) / 1_000_000


def usage_cost(u: dict) -> float | None:
    if "audio_seconds" in u:
        rate = ASR_PER_HOUR.get((u.get("provider", ""), u.get("model", "")))
        if rate is None:
            return None
        secs = max(u["audio_seconds"], GROQ_MIN_BILLED_S) if u.get("provider") == "groq" else u["audio_seconds"]
        return secs / 3600 * rate
    model = u.get("model", "")
    if model.startswith("groq:"):
        p = GROQ_LLM.get(model[5:])
        if not p:
            return None
        return (u.get("input_tokens", 0) * p["in"] + u.get("output_tokens", 0) * p["out"]) / 1_000_000
    return _gemini_cost(u)


def summarize_costs(usages: list[dict]) -> dict:
    total, unknown, by_purpose = 0.0, [], {}
    for u in usages:
        c = usage_cost(u)
        purpose = u.get("purpose") or ("transcribe_audio" if "audio_seconds" in u else "other")
        if c is None:
            unknown.append(u.get("model"))
            continue
        total += c
        by_purpose[purpose] = by_purpose.get(purpose, 0.0) + c
    return {
        "estimated_usd_at_paid_list_prices": round(total, 5),
        "by_stage_usd": {k: round(v, 5) for k, v in by_purpose.items()},
        "note": f"Estimate from measured usage x list prices as of {PRICES_AS_OF}. Free-tier calls are billed $0; "
                "the exact bill is in each provider's billing console.",
        "unpriced_models": sorted(set(m for m in unknown if m)),
        "api_calls": len(usages),
    }
