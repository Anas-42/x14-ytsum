"""Step ①: parse the YouTube link and run the pre-flight check on the video.

Pre-flight uses the official YouTube Data API (videos.list = 1 quota unit of the
free 10,000/day). If that is unavailable (no key, quota, network) we degrade to
YouTube's public oEmbed endpoint, which confirms existence but not duration.
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

import httpx

from .config import HTTP_TIMEOUT_S, MAX_VIDEO_DURATION_S, get_key
from .schema import ErrorCode, PipelineError, VideoInfo

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_HOSTS = {"youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com"}
_PATH_PREFIXES = ("shorts", "embed", "live", "v", "e")


def parse_video_id(url_or_id: str) -> str:
    """Extract the 11-character video ID from any common YouTube link format.

    Accepts: watch?v=, youtu.be/, /shorts/, /embed/, /live/, mobile & music
    subdomains, extra params like &t=30s, or a bare ID. Raises INVALID_URL otherwise.
    """
    s = (url_or_id or "").strip()
    if _ID_RE.match(s):
        return s
    if "://" not in s:
        s = "https://" + s
    try:
        p = urlparse(s)
    except ValueError:
        p = None
    if p and p.hostname:
        host = p.hostname.lower().removeprefix("www.")
        parts = [x for x in p.path.split("/") if x]
        candidate = None
        if host == "youtu.be" and parts:
            candidate = parts[0]
        elif host in _YT_HOSTS:
            if p.path == "/watch":
                candidate = (parse_qs(p.query).get("v") or [None])[0]
            elif len(parts) >= 2 and parts[0] in _PATH_PREFIXES:
                candidate = parts[1]
        if candidate and _ID_RE.match(candidate):
            return candidate
    raise PipelineError(ErrorCode.INVALID_URL, f"Not a recognisable YouTube video link: {url_or_id!r}")


def parse_iso8601_duration(value: str) -> float:
    """Convert YouTube's ISO-8601 duration (e.g. 'PT1H2M3S', 'P1DT2H') to seconds."""
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?", value or "")
    if not m:
        raise ValueError(f"Unrecognised ISO-8601 duration: {value!r}")
    d, h, mi, s = m.groups()
    return int(d or 0) * 86400 + int(h or 0) * 3600 + int(mi or 0) * 60 + float(s or 0)


def watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def get_video_info(url_or_id: str) -> VideoInfo:
    """Parse the link and verify the video is processable. Raises PipelineError if not."""
    video_id = parse_video_id(url_or_id)
    key = get_key("YOUTUBE_API_KEY")
    fallback_reason = "no YOUTUBE_API_KEY configured"
    if key:
        try:
            return _info_from_data_api(video_id, key)
        except PipelineError:
            raise  # definitive answer (unavailable / live) — don't second-guess it
        except Exception as e:  # quota, network, bad key → degrade, don't die
            fallback_reason = f"YouTube Data API failed ({type(e).__name__}: {str(e)[:120]})"
    info = _info_from_oembed(video_id)
    info.warnings.append(f"Used oEmbed fallback for pre-flight: {fallback_reason}. Duration unknown.")
    return info


def _info_from_data_api(video_id: str, key: str) -> VideoInfo:
    r = httpx.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={"part": "snippet,contentDetails,status,liveStreamingDetails", "id": video_id, "key": key},
        timeout=HTTP_TIMEOUT_S,
    )
    r.raise_for_status()
    items = r.json().get("items", [])
    if not items:
        # The API returns nothing for private, deleted and non-existent videos alike.
        raise PipelineError(
            ErrorCode.VIDEO_UNAVAILABLE,
            "Video is private, removed, or does not exist.",
            {"video_id": video_id},
        )
    it = items[0]
    sn, cd, st = it.get("snippet", {}), it.get("contentDetails", {}), it.get("status", {})
    lsd = it.get("liveStreamingDetails", {})

    live = sn.get("liveBroadcastContent", "none")
    # The snippet flag is unreliable for long-running streams; a stream that has started
    # but has no end time is still live.
    if lsd.get("actualStartTime") and not lsd.get("actualEndTime"):
        live = "live"
    if live in ("live", "upcoming"):
        raise PipelineError(
            ErrorCode.LIVE_NOT_SUPPORTED,
            f"Video is a {live} broadcast; only finished videos are supported.",
            {"video_id": video_id},
        )
    upload_status = st.get("uploadStatus")
    if upload_status in ("deleted", "failed", "rejected"):
        raise PipelineError(
            ErrorCode.VIDEO_UNAVAILABLE, f"Video upload status is '{upload_status}'.", {"video_id": video_id}
        )

    duration_s = parse_iso8601_duration(cd["duration"]) if cd.get("duration") else None
    if duration_s is not None and duration_s > MAX_VIDEO_DURATION_S:
        raise PipelineError(
            ErrorCode.VIDEO_TOO_LONG,
            f"Video is {duration_s / 3600:.1f} h long; the limit is {MAX_VIDEO_DURATION_S / 3600:.1f} h.",
            {"video_id": video_id, "duration_s": duration_s},
        )

    info = VideoInfo(
        video_id=video_id,
        url=watch_url(video_id),
        title=sn.get("title"),
        channel=sn.get("channelTitle"),
        duration_s=duration_s,
        privacy=st.get("privacyStatus"),
        live_status=live,
        has_captions=(cd.get("caption") == "true"),
        default_audio_language=sn.get("defaultAudioLanguage"),
        age_restricted=cd.get("contentRating", {}).get("ytRating") == "ytAgeRestricted",
        info_source="youtube_data_api",
    )
    if info.privacy == "unlisted":
        info.warnings.append("Unlisted video: Gemini YouTube-URL input only supports public videos.")
    if info.age_restricted:
        info.warnings.append("Age-restricted video: caption and audio retrieval may fail.")
    if cd.get("regionRestriction"):
        info.warnings.append("Video has regional restrictions; availability depends on server location.")
    return info


def _info_from_oembed(video_id: str) -> VideoInfo:
    """No-key fallback. 404/400 → doesn't exist. 401/403 is ambiguous (private OR embedding
    disabled), so we proceed with a warning and let the transcript sources decide."""
    url = watch_url(video_id)
    warnings: list[str] = []
    title = channel = None
    try:
        r = httpx.get(
            "https://www.youtube.com/oembed", params={"url": url, "format": "json"}, timeout=HTTP_TIMEOUT_S
        )
        if r.status_code in (400, 404):
            raise PipelineError(
                ErrorCode.VIDEO_UNAVAILABLE, "Video is removed or does not exist.", {"video_id": video_id}
            )
        if r.status_code in (401, 403):
            warnings.append("oEmbed refused (video may be private or have embedding disabled).")
        elif r.is_success:
            data = r.json()
            title, channel = data.get("title"), data.get("author_name")
    except httpx.HTTPError as e:
        warnings.append(f"oEmbed check failed: {type(e).__name__}")
    return VideoInfo(
        video_id=video_id, url=url, title=title, channel=channel, info_source="oembed_fallback", warnings=warnings
    )
