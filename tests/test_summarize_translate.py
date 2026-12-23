import pytest

from ytsum import llm, summarize, translate
from ytsum.llm import Usage
from ytsum.schema import ErrorCode, PipelineError, Segment

SEGS = [Segment(i * 30.0, i * 30.0 + 30, f"line number {i} talks about topic {i} in detail") for i in range(20)]
URL = "https://www.youtube.com/watch?v=abcdefghijk"


def fake_llm(monkeypatch, responses):
    calls = []

    def gen(specs, system, user, schema, purpose):
        calls.append(user)
        r = responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return (r(user) if callable(r) else r), Usage(model="fake", purpose=purpose)

    monkeypatch.setattr(llm, "generate_text_json", gen)
    return calls


def kp(text, ids):
    return {"point": text, "line_ids": ids}


def test_timestamps_come_from_cited_lines_not_the_model():
    data = {"summary": "s", "key_points": [kp("b", [10]), kp("a", [2, 3])], "enough_content": True}
    s, points, w = summarize.validate(data, SEGS, URL)
    assert [(p.point, p.start, p.timestamp) for p in points] == [("a", 60.0, "01:00"), ("b", 300.0, "05:00")]
    assert points[0].url == URL + "&t=60s"


def test_invalid_ids_dropped_and_ungrounded_points_removed():
    data = {"summary": "s", "key_points": [kp("ok", [1, 999]), kp("invented", [500]), kp("none", [])], "enough_content": True}
    _, points, w = summarize.validate(data, SEGS, URL)
    assert [p.point for p in points] == ["ok"] and points[0].line_ids == [1]
    assert any("invalid line id" in x for x in w) and sum("without valid supporting" in x for x in w) == 2


def test_more_than_max_points_truncated():
    data = {"summary": "s", "key_points": [kp(f"p{i}", [i]) for i in range(12)], "enough_content": True}
    _, points, w = summarize.validate(data, SEGS, URL)
    assert len(points) == 8


def test_hours_format():
    assert summarize.fmt_ts(3723) == "1:02:03" and summarize.fmt_ts(65) == "01:05"


def test_summary_retries_once_when_too_few_points(monkeypatch):
    few = {"summary": "s", "key_points": [kp("a", [1])], "enough_content": True}
    good = {"summary": "s", "key_points": [kp(f"p{i}", [i]) for i in range(5)], "enough_content": True}
    calls = fake_llm(monkeypatch, [few, good])
    s, usages = summarize.summarize(SEGS, "en", URL)
    assert len(s.key_points) == 5 and len(calls) == 2 and "only 1 valid key points" in calls[1]


def test_summary_fails_clearly_instead_of_inventing(monkeypatch):
    bad = {"summary": "s", "key_points": [kp("a", [999])], "enough_content": True}
    fake_llm(monkeypatch, [bad, bad])
    with pytest.raises(PipelineError) as e:
        summarize.summarize(SEGS, "en", URL)
    assert e.value.code == ErrorCode.SUMMARY_FAILED


def test_summary_all_models_down_is_clear_error(monkeypatch):
    fake_llm(monkeypatch, [llm.AllModelsFailed(["m1: 503", "m2: 429"])])
    with pytest.raises(PipelineError) as e:
        summarize.summarize(SEGS, "en", URL)
    assert e.value.code == ErrorCode.SUMMARY_FAILED and len(e.value.details["errors"]) == 2


# ---- translation ----


def test_same_language_skips_translation():
    out, usages, w = translate.translate(SEGS, "ar", "ar")
    assert out is None and usages == [] and "already" in w[0]


def test_translation_keeps_timestamps_and_retries_missing_lines(monkeypatch):
    segs = SEGS[:5]

    def first(user):  # model "forgets" line 3
        return {"translations": [{"id": i, "text": f"T{i}"} for i in range(5) if i != 3]}

    calls = fake_llm(monkeypatch, [first, {"translations": [{"id": 3, "text": "T3"}]}])
    out, usages, w = translate.translate(segs, "en", "ar")
    assert [s.text for s in out] == ["T0", "T1", "T2", "T3", "T4"]
    assert [s.start for s in out] == [s.start for s in segs] and len(calls) == 2 and not w


def test_untranslatable_lines_flagged_not_dropped(monkeypatch):
    segs = SEGS[:3]
    fake_llm(monkeypatch, [{"translations": [{"id": 0, "text": "T0"}]}, {"translations": []}])
    out, _, w = translate.translate(segs, "en", "ar")
    assert len(out) == 3 and out[1].text == segs[1].text and "could not be translated" in w[0]


def test_batches_respect_size():
    b = translate.make_batches(SEGS, max_chars=200)
    assert sum(len(x) for x in b) == len(SEGS) and all(len(x) <= 5 for x in b)


def test_summary_in_wrong_language_is_retried(monkeypatch):
    # Seen live: asked for English, the model answered in Arabic (the transcript's language).
    arabic = {"summary": "شرح درس التمييز", "key_points": [kp(f"نقطة {i}", [i]) for i in range(5)], "enough_content": True}
    english = {"summary": "Explains the lesson", "key_points": [kp(f"point {i}", [i]) for i in range(5)], "enough_content": True}
    calls = fake_llm(monkeypatch, [arabic, english])
    s, _ = summarize.summarize(SEGS, "en", URL)
    assert s.summary == "Explains the lesson" and len(calls) == 2
    assert "not in English" in calls[1] and calls[0].rstrip().endswith("in English.")


def test_summary_wrong_language_twice_fails_clearly(monkeypatch):
    english = {"summary": "Explains the lesson", "key_points": [kp(f"point {i}", [i]) for i in range(5)], "enough_content": True}
    fake_llm(monkeypatch, [english, english])
    with pytest.raises(PipelineError) as e:
        summarize.summarize(SEGS, "ar", URL)
    assert e.value.code == ErrorCode.SUMMARY_FAILED and "wrong language" in e.value.message


def test_wrong_language_detector():
    P = summarize.KeyPoint
    pts = [P("Grammar lesson about tamyeez", 0, "00:00", URL, [0])]
    assert not summarize.wrong_language("An English summary mentioning التمييز once", pts, "en")
    assert summarize.wrong_language("ملخص عربي كامل للدرس", [], "en")
    assert summarize.wrong_language("An English summary", pts, "ar")
