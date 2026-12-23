import pytest

from ytsum.schema import ErrorCode, PipelineError
from ytsum.youtube import get_video_info, parse_iso8601_duration, parse_video_id

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        VID,
        f"https://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?v={VID}&t=42s&list=PL123",
        f"https://m.youtube.com/watch?feature=share&v={VID}",
        f"https://music.youtube.com/watch?v={VID}",
        f"https://youtu.be/{VID}?si=abc",
        f"youtu.be/{VID}",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://www.youtube.com/embed/{VID}",
        f"https://www.youtube.com/live/{VID}?feature=share",
        f"  https://www.youtube.com/watch?v={VID}  ",
    ],
)
def test_parse_video_id_accepts_common_formats(url):
    assert parse_video_id(url) == VID


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "hello world",
        "https://vimeo.com/123456",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/channel/UC1234567890",
        "https://evil.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_parse_video_id_rejects_invalid(bad):
    with pytest.raises(PipelineError) as e:
        parse_video_id(bad)
    assert e.value.code == ErrorCode.INVALID_URL


@pytest.mark.parametrize(
    "iso,seconds",
    [("PT3M34S", 214), ("PT1H2M3S", 3723), ("PT45S", 45), ("PT2H", 7200), ("P1DT1H", 90000), ("P0D", 0)],
)
def test_parse_iso8601_duration(iso, seconds):
    assert parse_iso8601_duration(iso) == seconds


# ---- live tests (real network + YOUTUBE_API_KEY) ----


@pytest.mark.live
def test_live_public_video():
    info = get_video_info(f"https://youtu.be/{VID}")
    assert info.info_source == "youtube_data_api"
    assert info.duration_s == 214 and info.privacy == "public" and info.has_captions is True


@pytest.mark.live
def test_live_nonexistent_video():
    with pytest.raises(PipelineError) as e:
        get_video_info("AAAAAAAAAAA")
    assert e.value.code == ErrorCode.VIDEO_UNAVAILABLE


@pytest.mark.live
def test_live_oembed_fallback_without_key(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "")
    info = get_video_info(VID)
    assert info.info_source == "oembed_fallback" and info.duration_s is None and info.title
    with pytest.raises(PipelineError) as e:
        get_video_info("AAAAAAAAAAA")
    assert e.value.code == ErrorCode.VIDEO_UNAVAILABLE


@pytest.mark.live
def test_live_bad_key_degrades_to_oembed(monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "invalid-key")
    info = get_video_info(VID)
    assert info.info_source == "oembed_fallback"
    assert any("Data API failed" in w for w in info.warnings)


@pytest.mark.live
def test_live_247_stream_is_rejected():
    # 24/7 lofi stream: snippet says "none" but it is live / multi-year long → must be refused.
    with pytest.raises(PipelineError) as e:
        get_video_info("jfKfPfyJRdk")
    assert e.value.code in (ErrorCode.LIVE_NOT_SUPPORTED, ErrorCode.VIDEO_TOO_LONG)
