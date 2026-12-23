import pytest

from ytsum import cache, cost, pipeline, summarize, translate
from ytsum.schema import ErrorCode, PipelineError, Segment, SourceAttempt, Transcript, VideoInfo
from ytsum.summarize import KeyPoint, Summary

VID = "abcdefghijk"


@pytest.fixture(autouse=True)
def tmp_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "CACHE_PATH", str(tmp_path / "c.sqlite"))


@pytest.fixture
def fakes(monkeypatch):
    calls = {"info": 0, "transcript": 0, "translate": 0, "summary": 0}
    info = VideoInfo(video_id=VID, url=f"https://www.youtube.com/watch?v={VID}", title="T", duration_s=60)

    def get_info(url):
        calls["info"] += 1
        return info

    def get_transcript(info, lang, order):
        calls["transcript"] += 1
        segs = [Segment(i * 5.0, i * 5.0 + 5, f"words {i}") for i in range(10)]
        return Transcript(segs, "en", "captions_manual", usage=[{"model": "gemini-3-flash-preview", "purpose": "transcribe_video",
                                                                "input_tokens": 1000, "output_tokens": 100, "input_modalities": {"VIDEO": 1000}}]), \
            [SourceAttempt("captions", "ok")]

    def tr(segs, src, tgt):
        calls["translate"] += 1
        return (None, [], ["same"]) if src == tgt else ([Segment(s.start, s.end, "AR " + s.text) for s in segs], [], [])

    def summ(segs, lang, url, title):
        calls["summary"] += 1
        return Summary(lang, "summary", [KeyPoint("p", 0, "00:00", url, [0])] * 4, "fake", []), []

    monkeypatch.setattr(pipeline, "get_video_info", get_info)
    monkeypatch.setattr(pipeline, "get_transcript", get_transcript)
    monkeypatch.setattr(translate, "translate", tr)
    monkeypatch.setattr(summarize, "summarize", summ)
    return calls


def test_second_request_served_from_cache(fakes):
    r1 = pipeline.process(VID, "en")
    r2 = pipeline.process(f"https://youtu.be/{VID}", "en")
    assert r1["cached"] is False and r2["cached"] is True
    assert fakes == {"info": 1, "transcript": 1, "translate": 1, "summary": 1}  # nothing re-run


def test_other_language_reuses_transcript(fakes):
    pipeline.process(VID, "en")
    r = pipeline.process(VID, "ar")
    assert fakes["transcript"] == 1 and fakes["summary"] == 2
    assert r["text_source"]["transcript_from_cache"] is True and r["translation"]["segments"][0]["text"].startswith("AR")


def test_force_reprocesses(fakes):
    pipeline.process(VID, "en")
    pipeline.process(VID, "en", force=True)
    assert fakes["transcript"] == 2


def test_definitive_errors_negative_cached_transient_not(monkeypatch):
    n = {"calls": 0}

    def unavailable(url):
        n["calls"] += 1
        raise PipelineError(ErrorCode.VIDEO_UNAVAILABLE, "gone")

    monkeypatch.setattr(pipeline, "get_video_info", unavailable)
    for _ in range(2):
        with pytest.raises(PipelineError):
            pipeline.process(VID, "en")
    assert n["calls"] == 1  # second answered from negative cache

    cache.put_error("zzzzzzzzzzz", {"code": "ALL_SOURCES_FAILED", "message": "x"})
    assert cache.get_error("zzzzzzzzzzz") is None  # transient: never cached


def test_unsupported_language():
    with pytest.raises(PipelineError) as e:
        pipeline.process(VID, "fr")
    assert e.value.code == ErrorCode.INVALID_LANGUAGE


def test_cost_from_real_usage_numbers():
    usages = [
        {"model": "gemini-3-flash-preview", "purpose": "transcribe_video", "input_tokens": 11167, "output_tokens": 2374,
         "thinking_tokens": 0, "input_modalities": {"TEXT": 200, "VIDEO": 10967}},  # real numbers from experiment D
        {"provider": "groq", "model": "whisper-large-v3", "audio_seconds": 3600.0},
        {"provider": "groq", "model": "whisper-large-v3", "audio_seconds": 2.0},  # billed as 10 s minimum
        {"model": "gemini-3.7-flash", "purpose": "summary", "input_tokens": 10, "output_tokens": 10},  # unpriced
    ]
    c = cost.summarize_costs(usages)
    expected = (11167 * 0.50 + 2374 * 3.00) / 1e6 + 0.111 + 10 / 3600 * 0.111
    assert c["estimated_usd_at_paid_list_prices"] == round(expected, 5)
    assert c["unpriced_models"] == ["gemini-3.7-flash"]


def test_forced_source_order_is_cached_separately(fakes):
    auto = pipeline.process(VID, "en")
    forced = pipeline.process(VID, "en", order=["audio_asr"])
    assert forced["cached"] is False and fakes["transcript"] == 2  # did NOT reuse the auto result/transcript
    assert forced["source_mode"] == {"forced": True, "order": ["audio_asr"]}
    assert auto["source_mode"]["forced"] is False
    # forcing (even with force=True) never overwrites the normal auto cache entry
    pipeline.process(VID, "en", force=True, order=["audio_asr"])
    again = pipeline.process(VID, "en")
    assert again["cached"] is True and again["source_mode"]["forced"] is False
    # repeat forced request is served from its own cache
    assert pipeline.process(VID, "en", order=["audio_asr"])["cached"] is True


def test_default_order_is_treated_as_auto(fakes):
    pipeline.process(VID, "en")
    r = pipeline.process(VID, "en", order=list(pipeline.SOURCE_ORDER))
    assert r["cached"] is True and r["source_mode"]["forced"] is False


def test_unknown_source_rejected(fakes):
    with pytest.raises(PipelineError) as e:
        pipeline.process(VID, "en", order=["telepathy"])
    assert e.value.code == ErrorCode.CONFIG_ERROR and fakes["info"] == 0


def test_forced_no_speech_does_not_block_auto(fakes, monkeypatch):
    def no_speech(info, lang, order):
        raise PipelineError(ErrorCode.NO_SPEECH, "none")
    real = pipeline.get_transcript
    monkeypatch.setattr(pipeline, "get_transcript", no_speech)
    with pytest.raises(PipelineError):
        pipeline.process(VID, "en", order=["audio_asr"])
    monkeypatch.setattr(pipeline, "get_transcript", real)  # the fake from `fakes`
    assert pipeline.process(VID, "en")["cached"] is False  # auto ran normally, not blocked by the forced error
