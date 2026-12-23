from ytsum.schema import Segment
from ytsum.segments import split_long, words_to_lines


def test_words_to_lines_never_exceeds_max_and_keeps_exact_word_times():
    # one fluent 60 s "utterance": a word every 0.5 s, no pauses, no punctuation (the real Deepgram failure)
    words = [(i * 0.5, i * 0.5 + 0.4, f"w{i}") for i in range(120)]
    lines = words_to_lines(words, max_s=10)
    assert all(e - s <= 10 for s, e, _ in lines)
    assert lines[0][0] == 0.0 and lines[-1][1] == words[-1][1]
    assert " ".join(t for _, _, t in lines).split() == [w[2] for w in words]  # nothing lost or reordered


def test_words_to_lines_breaks_on_sentence_end_and_pause():
    words = [(0, 1, "مرحبا"), (1, 2, "بكم."), (2, 3, "اليوم"), (3, 4, "نتكلم"), (6, 7, "بعد"), (7, 8, "توقف")]
    lines = words_to_lines(words, max_s=10, min_sentence_s=1.5)
    assert [t for _, _, t in lines] == ["مرحبا بكم.", "اليوم نتكلم", "بعد توقف"]


def test_split_long_real_57s_line():
    text = "وضعف. وفي علامه ثانيه تقدر تشوفها بنفسك، اذا صار لون البول غامق وريحته قويه " * 6
    seg = Segment(148.5, 205.4, text.strip())
    out, n = split_long([seg, Segment(205.4, 209.0, "قصير")], max_s=10)
    assert n == 1 and len(out) >= 7
    assert all(s.end - s.start <= 10.01 for s in out)
    assert out[0].start == 148.5 and out[-2].end == 205.4 and out[-1].text == "قصير"
    assert " ".join(s.text for s in out[:-1]).split() == seg.text.split()  # text preserved exactly
    assert all(a.end == b.start for a, b in zip(out, out[1:]))  # contiguous, monotonic


def test_split_long_leaves_short_or_single_word_lines():
    segs = [Segment(0, 9.9, "short line"), Segment(10, 40, "oneword")]
    out, n = split_long(segs, max_s=10)
    assert out == segs and n == 0


def test_lone_word_fragment_joins_next_line():  # live case: "الذهاب" alone for 0.08 s before a 1 s pause
    words = [(11.76, 12.5, "وفي"), (12.5, 13.5, "يدك"), (13.5, 14.8, "تذكره."), (14.8, 14.88, "الذهاب"),
             (15.93, 16.3, "تم."), (16.3, 17.0, "وفجاه"), (17.0, 18.0, "تشوف")]
    lines = words_to_lines(words, max_s=10, min_sentence_s=2.5)
    texts = [t for _, _, t in lines]
    assert "الذهاب" not in texts and any(t.startswith("الذهاب تم.") for t in texts)
    assert all(e - s <= 10 for s, e, _ in lines)
