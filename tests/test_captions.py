"""Track selection + cleaning tests. Track lists mirror REAL videos found on 2026-12-23
(see docs/TEST_RESULTS.md), including YouTube metadata errors."""

import pytest

from ytsum.schema import VideoInfo
from ytsum.sources import captions
from ytsum.sources.captions import Track, arabic_ratio, choose_track, clean_text, to_segments


def T(spec: str) -> list[Track]:
    """'ar:MAN en:asr' → [Track('ar', False), Track('en', True)]"""
    return [Track(s.split(":")[0], s.split(":")[1] == "asr") for s in spec.split()]


def test_english_ted_picks_human_track_high():  # RcGyVTAoXEU (subset)
    c = choose_track(T("ru:MAN pt-BR:MAN en:MAN en:asr ar:MAN"), "en")
    assert (c.track, c.quality) == (Track("en", False), "high")


def test_arabic_human_track_high():  # ZXfhxq-0fgE
    c = choose_track(T("ar:MAN ar:asr en:MAN"), "ar")
    assert (c.track, c.quality) == (Track("ar", False), "high")


def test_arabic_talk_mislabelled_as_english():  # 1u36eUZW9F0: metadata en-US, but tracks say Arabic
    c = choose_track(T("ar:MAN ar:asr"), "en-US")
    assert (c.track.lang, c.quality, c.spoken_lang) == ("ar", "high", "ar")


def test_english_video_with_zulu_auto_track_is_low():  # S3_l9Q-fBZk
    c = choose_track(T("zu:asr"), "en")
    assert c.quality == "low" and any("disagree" in n for n in c.notes)


def test_translation_only_human_tracks_fall_back_to_auto_arabic_low():  # luGMkYl6QpU
    c = choose_track(T("tr:MAN en:MAN ar:asr"), "ar")
    assert (c.track, c.quality) == (Track("ar", True), "low")


def test_arabic_auto_only_is_low():  # KW9YVRiNAqE
    c = choose_track(T("ar:asr"), "ar")
    assert c.quality == "low"


def test_english_auto_only_is_medium():  # GOqEl4ADyVk
    c = choose_track(T("en:asr"), "en-US")
    assert (c.track, c.quality) == (Track("en", True), "medium")


def test_unknown_language_manual_only_prefers_user_language():  # e.g. 5Jvo4Uwutrc with no metadata
    c = choose_track(T("fr:MAN ar:MAN"), None, preferred=["ar"])
    assert (c.track.lang, c.quality) == ("ar", "medium")


def test_zxx_metadata_treated_as_unknown():  # cp1rweMWAwQ
    c = choose_track(T("ar:asr"), "zxx")
    assert c.spoken_lang == "ar" and c.quality == "low"


def test_no_tracks():
    assert choose_track([], "en") is None


def test_only_translations_without_asr_returns_none():
    assert choose_track(T("fr:MAN de:MAN"), "en") is None


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("[♪♪♪]", ""),
        ("♪ We're no strangers to love ♪", "We're no strangers to love"),
        ("[Music] hello\nworld [Applause]", "hello world"),
        ("[موسيقى] مرحبا بكم", "مرحبا بكم"),
        ("(تصفيق) شكرا", "شكرا"),
        ("<i>emphasis</i> here", "emphasis here"),
        (">> Speaker two talking", "Speaker two talking"),
        ("normal (parenthetical remark) text", "normal (parenthetical remark) text"),
    ],
)
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


def test_to_segments_drops_marker_only_lines_and_computes_end():
    segs = to_segments([{"text": "[Music]", "start": 0, "duration": 2}, {"text": "hi", "start": 2.5, "duration": 1.5}])
    assert len(segs) == 1 and segs[0].start == 2.5 and segs[0].end == 4.0


def test_to_segments_drops_subtitle_credit_lines():  # seen on ZXfhxq-0fgE (TED-Ed Arabic)
    segs = to_segments([
        {"text": "المترجم: sherif Hany المدقّق: Hani Eldalees", "start": 0, "duration": 7},
        {"text": "Translator: Jane Doe Reviewer: John Roe", "start": 0, "duration": 7},
        {"text": "الساعة تشير إلى الخامسة مساءً", "start": 7.7, "duration": 5},
    ])
    assert [s.text for s in segs] == ["الساعة تشير إلى الخامسة مساءً"]


def test_arabic_ratio():
    assert arabic_ratio("مرحبا بكم في القناة") == 1.0
    assert arabic_ratio("hello world") == 0.0
    assert arabic_ratio("123 !!!") == 0.0


@pytest.mark.live
def test_live_fetch_english_manual():
    info = VideoInfo(video_id="dQw4w9WgXcQ", url="", default_audio_language="en")
    t = captions.fetch(info)
    assert t.source == "captions_manual" and t.quality == "high" and t.language == "en"
    assert len(t.segments) > 40 and all("♪" not in s.text for s in t.segments)


@pytest.mark.live
def test_live_no_tracks_fails_fast_without_scraping(monkeypatch):
    # 9hz6WiWEBA4 has no caption tracks per official API → must not call the unofficial endpoint.
    def boom(*a, **k):
        raise AssertionError("unofficial endpoint must not be called")

    monkeypatch.setattr(captions.YouTubeTranscriptApi, "list", boom)
    info = VideoInfo(video_id="9hz6WiWEBA4", url="", default_audio_language="ar")
    with pytest.raises(captions.SourceError) as e:
        captions.fetch(info)
    assert "No caption tracks" in e.value.reason
