from ytsum.sources.audio_asr import filter_whisper_segments, merge_fragments, plan_chunks


def test_plan_chunks_single():
    assert plan_chunks(300, chunk_s=600) == [(0.0, 300, 0.0, 300)]


def test_plan_chunks_long_with_overlap():
    c = plan_chunks(1500, chunk_s=600, overlap_s=5)
    assert c == [(0.0, 600, 0.0, 605), (600, 1200, 595, 1205), (1200, 1500, 1195, 1500)]


def test_merge_fragments_joins_until_sentence_end():  # mirrors real Deepgram output
    segs = [(0.0, 3.28, "مرحبا بكم في هذه الحلقه."), (3.28, 4.72, "اليوم سنتحدث"), (4.72, 5.92, "عن ذكاء"),
            (6.0, 8.56, "الستناوي وكيف يغير الطريقه"), (8.56, 9.36, "عملنا.")]
    out = merge_fragments(segs)
    assert [t for _, _, t in out] == ["مرحبا بكم في هذه الحلقه.", "اليوم سنتحدث عن ذكاء الستناوي وكيف يغير الطريقه عملنا."]


def test_merge_fragments_splits_on_pause_and_clamps_overlap():
    segs = [(15.62, 35.22, "القرارات."), (24.41, 27.54, "في الختام")]  # real overlap from Deepgram
    out = merge_fragments(segs, max_len_s=15)
    assert len(out) == 2 and out[0][1] == 24.41


def test_filter_whisper_drops_hallucinations():
    segs = [
        {"start": 0, "end": 5, "text": "real speech", "no_speech_prob": 0.01, "avg_logprob": -0.2, "compression_ratio": 1.3},
        {"start": 5, "end": 10, "text": "Thanks for watching!", "no_speech_prob": 0.9, "avg_logprob": -1.5, "compression_ratio": 1.0},
        {"start": 10, "end": 15, "text": "la la la la la la la la", "no_speech_prob": 0.1, "avg_logprob": -0.3, "compression_ratio": 3.1},
    ]
    kept, dropped = filter_whisper_segments(segs)
    assert [t for _, _, t in kept] == ["real speech"] and dropped == 2


# --- language-detection guard (real failure: JTBWXcLXKD8, Gulf Arabic detected as Swedish → false NO_SPEECH)
from ytsum.sources import audio_asr as _A  # noqa: E402


def _fake_deepgram(results):
    calls = []

    def call(path, model, lang):
        calls.append(lang)
        segs, det = results[lang]
        return segs, {"provider": "deepgram", "model": model, "audio_seconds": 120.0}, det, []
    return call, calls


def test_deepgram_wrong_autodetect_is_rerun_with_supported_languages(monkeypatch):
    call, calls = _fake_deepgram({
        None: ([(0, 2, "Tefte Haionek, Ralmal, Bacher")], "sv"),
        "ar": ([(0, 2, "تفتح عيونك رمل بحر ولا احد اخر شي تتذكره")], "ar"),
        "en": ([(0, 2, "Open your eyes")], "en"),
    })
    monkeypatch.setattr(_A, "_deepgram_call", call)
    segs, usage, det, notes = _A.asr_deepgram(None, "nova-3", None)
    assert calls == [None, "ar", "en"]
    assert det == "ar" and segs[0][2].startswith("تفتح")
    assert usage["audio_seconds"] == 360.0  # all three calls are billed and reported
    assert "sv" in notes[0]


def test_deepgram_no_rerun_when_detection_is_supported_or_language_given(monkeypatch):
    call, calls = _fake_deepgram({None: ([(0, 2, "hello there")], "en-US"), "ar": ([(0, 2, "مرحبا")], "ar")})
    monkeypatch.setattr(_A, "_deepgram_call", call)
    _A.asr_deepgram(None, "nova-3", None)
    _A.asr_deepgram(None, "nova-3", "ar")
    assert calls == [None, "ar"]  # no extra calls


import shutil as _shutil  # noqa: E402
import pytest as _pytest  # noqa: E402


@_pytest.mark.skipif(_shutil.which("ffmpeg") is None, reason="needs ffmpeg on PATH")
def test_fetch_records_download_evidence(monkeypatch, tmp_path):
    """Real ffmpeg/ffprobe on a generated 3 s tone; only the YouTube download and the ASR API are faked."""
    import shutil
    import subprocess
    from pathlib import Path

    from ytsum.schema import VideoInfo

    tone = tmp_path / "tone.m4a"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3", str(tone)], check=True)

    def fake_download(url, workdir: Path):
        dst = workdir / "source.m4a"
        shutil.copy(tone, dst)
        return dst

    monkeypatch.setattr(_A, "download_audio", fake_download)
    monkeypatch.setattr(_A, "transcribe_chunk", lambda piece, lang, providers=None: (
        [(0.0, 2.5, "كلام")], {"provider": "deepgram", "model": "nova-3", "audio_seconds": 3.0}, "ar", [], "deepgram:nova-3"))
    t = _A.fetch(VideoInfo(video_id="x" * 11, url="https://youtu.be/xxxxxxxxxxx", duration_s=3.0), "ar")
    ev = t.evidence
    assert ev["downloaded_bytes"] > 0 and ev["downloaded_file"] == "audio.m4a"
    assert abs(ev["downloaded_audio_seconds"] - 3.0) < 0.2 and ev["video_duration_seconds"] == 3.0
    assert ev["asr_providers_per_chunk"] == ["deepgram:nova-3"] and ev["chunks"] == 1
    assert ev["asr_audio_seconds_billed"] == 3.0 and ev["audio_deleted_after_use"] is True
