"""Monthly AI/API cost model for 500 videos/day (used in docs/ARCHITECTURE.md).

Per-hour unit costs are MEASURED (docs/TEST_RESULTS.md, paid list prices 2026-12-23). Volumes and
source mix are ASSUMPTIONS, varied across three scenarios. Run: python scripts/cost_model.py
"""

# measured $ per hour of video (TEST_RESULTS T1–T9)
TRANSCRIBE = {"captions": 0.0, "gemini": 0.16, "audio": 0.26}
TRANSLATE_PER_H = 0.13          # when output language != spoken language
SUMMARY_PER_H = 0.03
PROXY_PER_H = 53 / 1024 * 4.0   # 53 MB audio per hour (measured T8: 14.7 MB / 16.6 min) × $4/GB residential proxy
TEXT_PRICE_JAN27 = 2.0          # gemini-3.6-flash text price doubles on 2027-01-01 (PROVIDERS.md §4)

SCENARIOS = {
    #            avg min, cache hit, share needing translation, source mix
    "low":  dict(minutes=10, cache=0.30, translate=0.40, mix={"captions": 0.45, "gemini": 0.53, "audio": 0.02}),
    "base": dict(minutes=20, cache=0.20, translate=0.50, mix={"captions": 0.35, "gemini": 0.60, "audio": 0.05}),
    "high": dict(minutes=40, cache=0.10, translate=0.60, mix={"captions": 0.25, "gemini": 0.65, "audio": 0.10}),
}


def monthly(s, text_mult=1.0):
    fresh = 500 * 30 * (1 - s["cache"])
    hours = fresh * s["minutes"] / 60
    transcribe = sum(s["mix"][k] * (TRANSCRIBE[k] + (PROXY_PER_H if k == "audio" else 0)) for k in s["mix"])
    text = (s["translate"] * TRANSLATE_PER_H + SUMMARY_PER_H) * text_mult
    return fresh, hours, hours * transcribe, hours * text


if __name__ == "__main__":
    print(f"{'scenario':8} {'fresh/mo':>9} {'hours/mo':>9} {'transcribe$':>12} {'text$':>8} {'AI total$':>10} {'AI total$ (2027 text price)':>28}")
    for name, s in SCENARIOS.items():
        f, h, t, x = monthly(s)
        _, _, t2, x2 = monthly(s, TEXT_PRICE_JAN27)
        print(f"{name:8} {f:9.0f} {h:9.0f} {t:12.0f} {x:8.0f} {t + x:10.0f} {t2 + x2:28.0f}")
