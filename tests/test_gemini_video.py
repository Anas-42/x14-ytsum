import pytest

from ytsum.schema import Segment
from ytsum.sources.gemini_video import find_gaps, make_windows, merge_windows, normalise_window, parse_timestamp


def test_short_video_single_window():
    assert make_windows(300) == [(0.0, float("inf"), None, None)]


def test_unknown_duration_single_window():
    assert make_windows(None) == [(0.0, float("inf"), None, None)]


def test_long_video_windows_cover_everything_with_overlap():
    w = make_windows(3723, window_s=900, overlap_s=15)  # 1:02:03
    assert len(w) == 5
    assert w[0] == (0.0, 900, 0.0, 915)
    assert w[1] == (900, 1800, 885, 1815)
    assert w[-1][1] == 3723 and w[-1][3] == 3723  # last window ends exactly at duration
    owned = [(a, b) for a, b, _, _ in w]
    assert all(owned[i][1] == owned[i + 1][0] for i in range(len(owned) - 1))  # no gaps, no overlap in ownership


@pytest.mark.parametrize(
    "v,s",
    [("1:02:03", 3723), ("62:03", 3723), ("02:03", 123), ("0:00:05", 5), ("[01:30]", 90), ("12.5", 12.5), (42, 42.0), ("abc", None), ("", None)],
)
def test_parse_timestamp(v, s):
    assert parse_timestamp(v) == s


def test_normalise_keeps_only_owned_segments():
    raw = [{"start": "0:14:50", "text": "overlap before"}, {"start": "0:15:10", "text": "mine"}, {"start": "0:30:05", "text": "overlap after"}]
    segs, warns = normalise_window(raw, 900, 1800, 885, 1815)
    assert [s.text for s in segs] == ["mine"] and not warns


def test_normalise_detects_relative_timestamps():
    raw = [{"start": "0:00:20", "text": "a"}, {"start": "0:05:00", "text": "b"}]
    segs, warns = normalise_window(raw, 900, 1800, 885, 1815)
    assert [s.start for s in segs] == [905, 1185]  # 885 + 20, 885 + 300 (both inside the owned range 900-1800)
    assert any("relative" in w for w in warns)


def test_normalise_drops_hallucinated_out_of_range_times():
    raw = [{"start": "0:15:00", "text": "ok"}, {"start": "2:00:00", "text": "nonsense"}]
    segs, warns = normalise_window(raw, 900, 1800, 885, 1815)
    assert [s.text for s in segs] == ["ok"] and any("out-of-range" in w for w in warns)


def test_merge_removes_boundary_duplicate_and_sets_end_times():
    w1 = [Segment(10, 10, "hello there"), Segment(895, 895, "this sentence crosses the boundary")]
    w2 = [Segment(901, 901, "this sentence crosses the boundary"), Segment(920, 920, "next")]
    out = merge_windows([w1, w2], duration_s=1000)
    assert [s.text for s in out] == ["hello there", "this sentence crosses the boundary", "next"]
    assert out[0].end == 40.0  # capped at start+30
    assert out[1].end == 920 and out[2].end == 950.0


def test_find_gaps_detects_silent_skip():  # mirrors the real 9hz6WiWEBA4 failure: 342 s → 902 s
    segs = [Segment(t, t, "x") for t in (0, 7, 14, 21, 342)]
    gaps = find_gaps(segs, own_start=0, own_end=600, min_gap=45)
    assert gaps == [(31.0, 342), (352.0, 600)]


def test_find_gaps_none_when_dense():
    segs = [Segment(t, t, "x") for t in range(0, 300, 8)]
    assert find_gaps(segs, 0, 300, 45) == []


def test_find_gaps_leading_silence():
    segs = [Segment(t, t, "x") for t in (60, 68, 76)]
    assert find_gaps(segs, 0, 90, 45) == [(0, 60)]
