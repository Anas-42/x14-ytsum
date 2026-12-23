"""Fallback behaviour of the manager, proven with fake sources (no network, no quota)."""

import pytest

from ytsum import pipeline, speech_gate
from ytsum.schema import ErrorCode, PipelineError, Segment, SourceError, Transcript, VideoInfo

SPEECH = "this is a perfectly normal sentence with plenty of real words in it for the gate"


def T(source, quality="high", n=10, text=SPEECH, lang="en"):
    return Transcript(segments=[Segment(i * 5, i * 5 + 5, text) for i in range(n)], language=lang, source=source, quality=quality)


def install(monkeypatch, behaviours: dict):
    calls = []

    def make(name, b):
        def fn(info, hint, pref):
            calls.append(name)
            if isinstance(b, Exception):
                raise b
            return b
        return fn

    monkeypatch.setattr(pipeline, "SOURCES", {k: make(k, v) for k, v in behaviours.items()})
    return calls


INFO = VideoInfo(video_id="x" * 11, url="u", duration_s=60, default_audio_language="en")
ORDER = ["captions", "gemini_video", "audio_asr"]


def test_good_captions_used_and_nothing_else_called(monkeypatch):
    calls = install(monkeypatch, {"captions": T("captions_manual"), "gemini_video": T("g"), "audio_asr": T("a")})
    t, attempts = pipeline.get_transcript(INFO, "en", ORDER)
    assert t.source == "captions_manual" and calls == ["captions"] and attempts[0].status == "ok"


def test_captions_fail_falls_back_to_gemini(monkeypatch):
    calls = install(monkeypatch, {"captions": SourceError("blocked"), "gemini_video": T("gemini_video"), "audio_asr": T("a")})
    t, attempts = pipeline.get_transcript(INFO, "en", ORDER)
    assert t.source == "gemini_video" and calls == ["captions", "gemini_video"]
    assert [(a.source, a.status) for a in attempts] == [("captions", "failed"), ("gemini_video", "ok")]


def test_two_failures_reach_third_source(monkeypatch):
    calls = install(monkeypatch, {"captions": SourceError("none"), "gemini_video": SourceError("quota"), "audio_asr": T("audio_asr")})
    t, attempts = pipeline.get_transcript(INFO, "en", ORDER)
    assert t.source == "audio_asr" and len(attempts) == 3


def test_low_quality_arabic_captions_escalate_then_better_source_wins(monkeypatch):
    install(monkeypatch, {"captions": T("captions_auto", "low", lang="ar"), "gemini_video": T("gemini_video", lang="ar"), "audio_asr": T("a")})
    t, attempts = pipeline.get_transcript(INFO, "ar", ORDER)
    assert t.source == "gemini_video" and attempts[0].status == "rejected"


def test_low_quality_backup_used_when_everything_else_fails(monkeypatch):
    install(monkeypatch, {"captions": T("captions_auto", "low"), "gemini_video": SourceError("quota"), "audio_asr": SourceError("bot check")})
    t, attempts = pipeline.get_transcript(INFO, "ar", ORDER)
    assert t.source == "captions_auto" and any("LOW-QUALITY" in w for w in t.warnings)


def test_all_fail_reports_every_reason(monkeypatch):
    install(monkeypatch, {"captions": SourceError("a"), "gemini_video": SourceError("b"), "audio_asr": SourceError("c")})
    with pytest.raises(PipelineError) as e:
        pipeline.get_transcript(INFO, "en", ORDER)
    assert e.value.code == ErrorCode.ALL_SOURCES_FAILED and len(e.value.details["attempts"]) == 3


def test_audio_source_finding_no_speech_stops_with_no_speech(monkeypatch):
    calls = install(monkeypatch, {"captions": SourceError("none"), "gemini_video": T("gemini_video", n=0), "audio_asr": T("a")})
    with pytest.raises(PipelineError) as e:
        pipeline.get_transcript(INFO, "en", ORDER)
    assert e.value.code == ErrorCode.NO_SPEECH and calls == ["captions", "gemini_video"]  # no wasted 3rd call


def test_crashing_source_does_not_kill_pipeline(monkeypatch):
    install(monkeypatch, {"captions": RuntimeError("bug"), "gemini_video": T("gemini_video"), "audio_asr": T("a")})
    t, attempts = pipeline.get_transcript(INFO, "en", ORDER)
    assert t.source == "gemini_video" and "unexpected RuntimeError" in attempts[0].reason


def test_order_without_gemini(monkeypatch):
    calls = install(monkeypatch, {"captions": SourceError("none"), "gemini_video": T("g"), "audio_asr": T("audio_asr")})
    t, _ = pipeline.get_transcript(INFO, "en", ["captions", "audio_asr"])
    assert t.source == "audio_asr" and "gemini_video" not in calls


# ---- speech gate ----


def test_gate_phantom_phrases_only_is_no_speech():
    t = Transcript([Segment(0, 5, "Thanks for watching!"), Segment(5, 9, "شكرا لكم على المشاهدة"), Segment(9, 12, "اشتركوا في القناة")], "en", "audio_asr")
    assert speech_gate.check(t, 240).has_speech is False


def test_gate_normal_speech_passes():
    assert speech_gate.check(T("x", n=20), 100).has_speech is True


def test_gate_low_density_long_video_is_no_speech():
    t = T("x", n=3)  # ~45 words over 20 minutes
    r = speech_gate.check(t, 1200)
    assert r.has_speech is False and "density" in r.reason


def test_gate_flags_repetition():
    t = Transcript([Segment(i, i + 1, "la la la la la la la la la la la") for i in range(20)], "en", "audio_asr")
    r = speech_gate.check(t, 60)
    assert r.has_speech and any("repetitive" in w for w in r.warnings)


def test_guess_lang_from_title():
    from ytsum.pipeline import guess_lang_from_title
    assert guess_lang_from_title("ايش بتسوي لو صحيت بجزيرة لحالك؟") == "ar"
    assert guess_lang_from_title("شرح درس التمييز | Grammar") == "ar"
    assert guess_lang_from_title("How to learn faster") is None  # Latin script is not assumed to be English
    assert guess_lang_from_title(None) is None
