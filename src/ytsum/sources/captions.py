"""Try 1: existing YouTube captions.

Strategy (minimises risky requests and never trusts a single language signal):
  1. Ask the OFFICIAL YouTube Data API (captions.list, 50 quota units) which tracks exist.
     No tracks → fail fast without touching the unofficial endpoint (avoids IP blocks).
  2. Infer the spoken language from the auto-generated (ASR) track language, cross-checked
     against the video's defaultAudioLanguage. Both are known to be wrong sometimes.
  3. Pick the best track and assign a quality level:
       human track in spoken language → high
       auto track, trusted language   → medium
       auto track, Arabic / conflicting language signals / wrong script → low
  4. Download the chosen track via youtube-transcript-api and strip non-speech markers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import httpx
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api import _errors as yte

from ..config import HTTP_TIMEOUT_S, LOW_CONFIDENCE_AUTO_CAPTION_LANGS, get_key, youtube_proxy
from ..schema import Segment, SourceError, Transcript, VideoInfo

NAME = "captions"


@dataclass(frozen=True)
class Track:
    lang: str  # as reported, e.g. "en-GB"
    is_generated: bool

    @property
    def base(self) -> str:
        return base_lang(self.lang)


@dataclass(frozen=True)
class TrackChoice:
    track: Track
    quality: str
    spoken_lang: str | None
    notes: tuple[str, ...] = ()


def base_lang(code: str | None) -> str | None:
    """'en-GB' → 'en', 'ar' → 'ar'. 'zxx' (no linguistic content) and empty → None."""
    if not code:
        return None
    b = code.split("-")[0].lower()
    return None if b in ("zxx", "und") else b


# ---------- track discovery ----------


def list_tracks_official(video_id: str) -> list[Track] | None:
    """Official captions.list. Returns None if the API can't be used (no key / error)."""
    key = get_key("YOUTUBE_API_KEY")
    if not key:
        return None
    try:
        r = httpx.get(
            "https://www.googleapis.com/youtube/v3/captions",
            params={"part": "snippet", "videoId": video_id, "key": key},
            timeout=HTTP_TIMEOUT_S,
        )
        r.raise_for_status()
    except httpx.HTTPError:
        return None
    return [
        Track(lang=i["snippet"]["language"], is_generated=i["snippet"]["trackKind"] == "asr")
        for i in r.json().get("items", [])
    ]


# ---------- track selection (pure logic, unit-tested) ----------


def choose_track(
    tracks: list[Track], default_audio_lang: str | None, preferred: list[str] | None = None
) -> TrackChoice | None:
    """Pick the best caption track and grade its quality. Returns None if nothing usable."""
    if not tracks:
        return None
    manual = [t for t in tracks if not t.is_generated]
    auto = [t for t in tracks if t.is_generated]
    asr_lang = auto[0].base if auto else None  # YouTube runs ASR in the language it detected
    meta_lang = base_lang(default_audio_lang)
    notes: list[str] = []

    # Determine the spoken language from two independent (and fallible) signals.
    if asr_lang and meta_lang and asr_lang != meta_lang:
        manual_langs = {t.base for t in manual}
        if asr_lang in manual_langs and meta_lang not in manual_langs:
            spoken, conflict = asr_lang, False  # a human track agrees with the ASR language
        elif meta_lang in manual_langs and asr_lang not in manual_langs:
            spoken, conflict = meta_lang, False
        else:
            spoken, conflict = asr_lang, True
            notes.append(f"Language signals disagree (auto track '{asr_lang}' vs metadata '{meta_lang}').")
    else:
        spoken, conflict = asr_lang or meta_lang, False

    # 1) Human track in the spoken language → high quality.
    if spoken:
        for t in manual:
            if t.base == spoken:
                return TrackChoice(t, "high", spoken, tuple(notes))
    # 2) Spoken language unknown, but human tracks exist: prefer the user's languages, else first.
    if not spoken and manual:
        pref = [base_lang(p) for p in (preferred or [])]
        pick = next((t for p in pref for t in manual if t.base == p), manual[0])
        notes.append("Spoken language unknown; human track may be a translation.")
        return TrackChoice(pick, "medium", pick.base, tuple(notes))
    # 3) Auto track.
    if auto:
        t = auto[0]
        if conflict:
            quality = "low"
        elif t.base in LOW_CONFIDENCE_AUTO_CAPTION_LANGS:
            quality = "low"
            notes.append(f"Auto-generated '{t.base}' captions are known to be unreliable.")
        else:
            quality = "medium"
        return TrackChoice(t, quality, spoken or t.base, tuple(notes))
    # Only human tracks in languages other than the spoken one (translations): not a transcript.
    return None


# ---------- cleaning (pure logic, unit-tested) ----------

_NON_SPEECH = re.compile(
    r"\[[^\]]*\]"  # [Music], [موسيقى], [Applause], [تصفيق] ...
    r"|\((?:[^)]*?)(?:music|applause|laughter|laughs|موسيقى|تصفيق|ضحك)(?:[^)]*?)\)"
    r"|<[^>]+>"  # HTML-ish tags like <i>
    r"|[♪♫🎵🎶]"
    r"|^\s*>>\s*",  # speaker-change markers
    re.IGNORECASE,
)
# Subtitle credit lines (common on TED/TEDx/TED-Ed tracks) are not speech.
_CREDIT_LINE = re.compile(
    r"^\s*(?:المترجم|المترجمة|المدقق|المدقّق|المدققة|ترجمة|تدقيق|Translator|Reviewer|Transcriber)\s*:",
    re.IGNORECASE,
)
_ARABIC_CHAR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)


def clean_text(text: str) -> str:
    t = text.replace("\n", " ")
    t = _NON_SPEECH.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def arabic_ratio(text: str) -> float:
    """Share of letters that are Arabic script (0..1). Used as a sanity check on 'ar' tracks."""
    letters = _LETTER.findall(text)
    if not letters:
        return 0.0
    return sum(1 for c in letters if _ARABIC_CHAR.match(c)) / len(letters)


def to_segments(raw: list[dict]) -> list[Segment]:
    segs = []
    for r in raw:
        text = clean_text(r.get("text", ""))
        if text and not _CREDIT_LINE.match(text):
            start = float(r["start"])
            segs.append(Segment(start=start, end=start + float(r.get("duration", 0.0)), text=text))
    return segs


# ---------- the source ----------


def fetch(info: VideoInfo, preferred_langs: list[str] | None = None) -> Transcript:
    """Return the best available caption transcript, or raise SourceError."""
    vid = info.video_id
    proxy = youtube_proxy()
    if proxy:
        from youtube_transcript_api.proxies import GenericProxyConfig

        api = YouTubeTranscriptApi(proxy_config=GenericProxyConfig(http_url=proxy, https_url=proxy))
    else:
        api = YouTubeTranscriptApi()
    notes: list[str] = []

    official = list_tracks_official(vid)
    if official is not None and not official:
        raise SourceError("No caption tracks exist (official captions.list); skipped scraping.")

    try:
        listing = api.list(vid)
        tracks = official if official is not None else [
            Track(t.language_code, t.is_generated) for t in listing
        ]
        if official is None:
            notes.append("Official captions.list unavailable; used unofficial listing.")
        choice = choose_track(tracks, info.default_audio_language, preferred_langs)
        if choice is None:
            raise SourceError("Only translated caption tracks exist; no track in the spoken language.")
        finder = listing.find_generated_transcript if choice.track.is_generated else listing.find_manually_created_transcript
        raw = finder([choice.track.lang]).fetch().to_raw_data()
    except SourceError:
        raise
    except (yte.RequestBlocked, yte.IpBlocked) as e:
        raise SourceError(f"YouTube blocked the caption request ({type(e).__name__}).", retryable=True) from e
    except (yte.TranscriptsDisabled, yte.NoTranscriptFound) as e:
        raise SourceError(f"Captions not available ({type(e).__name__}).") from e
    except (yte.VideoUnavailable, yte.VideoUnplayable, yte.AgeRestricted, yte.PoTokenRequired) as e:
        raise SourceError(f"Caption retrieval not possible ({type(e).__name__}).") from e
    except yte.YouTubeTranscriptApiException as e:
        raise SourceError(f"Caption retrieval failed ({type(e).__name__}).", retryable=True) from e
    except httpx.HTTPError as e:
        raise SourceError(f"Network error fetching captions ({type(e).__name__}).", retryable=True) from e

    segments = to_segments(raw)
    if not segments:
        raise SourceError("Caption track contained no speech text (only non-speech markers).")

    quality = choice.quality
    notes.extend(choice.notes)
    lang = choice.track.base
    if lang == "ar" and arabic_ratio(" ".join(s.text for s in segments)) < 0.5:
        quality = "low"
        notes.append("Track labelled Arabic but text is mostly non-Arabic script.")

    return Transcript(
        segments=segments,
        language=lang,
        source="captions_auto" if choice.track.is_generated else "captions_manual",
        model="youtube_asr" if choice.track.is_generated else None,
        quality=quality,
        warnings=notes,
    )
