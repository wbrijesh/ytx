"""Fetch caption tracks from YouTube and choose which one to use."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional, Sequence

import requests
from youtube_transcript_api import (
    AgeRestricted,
    CouldNotRetrieveTranscript,
    FailedToCreateConsentCookie,
    InvalidVideoId,
    NoTranscriptFound,
    PoTokenRequired,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeRequestFailed,
    YouTubeTranscriptApi,
)
from youtube_transcript_api.proxies import GenericProxyConfig

from ytx.errors import (
    BLOCKED,
    FAILED,
    NETWORK,
    NO_TRANSCRIPT,
    UNAVAILABLE,
    YtxError,
)

TIMEOUT = (10, 30)  # seconds: connect, read


@dataclass(frozen=True)
class Segment:
    start: float
    duration: float
    text: str


@dataclass
class Transcript:
    video_id: str
    lang: str
    kind: str  # manual | generated | whisper
    segments: list[Segment]


@dataclass(frozen=True)
class Track:
    lang: str
    name: str
    kind: str  # manual | generated
    source: Any = field(default=None, compare=False, repr=False)




# ---- selection (pure functions, no network) --------------------------------


def same_language(a: str, b: str) -> bool:
    """True if two codes name the same language, ignoring region: de ~ de-DE."""
    return a.split("-")[0].lower() == b.split("-")[0].lower()


def spoken_language(tracks: Sequence[Track]) -> Optional[str]:
    """The language the video is spoken in, as far as captions reveal it.

    YouTube only auto-generates captions in the spoken language, so a
    generated track is the best signal. Failing that, the first manual track.
    """
    for t in tracks:
        if t.kind == "generated":
            return t.lang
    return tracks[0].lang if tracks else None


def _matching(tracks: Sequence[Track], lang: str) -> list[Track]:
    exact = [t for t in tracks if t.lang.lower() == lang.lower()]
    return exact or [t for t in tracks if same_language(t.lang, lang)]


def choose(
    tracks: Sequence[Track],
    langs: Sequence[str],
    *,
    allow_generated: bool = True,
) -> Optional[Track]:
    """Pick a track by the documented rules; None if nothing qualifies.

    For each language in priority order: a manual track, then a generated
    one. With no `langs`, the spoken language is used.
    """
    usable = [t for t in tracks if allow_generated or t.kind == "manual"]
    if not langs:
        spoken = spoken_language(tracks)
        langs = [spoken] if spoken else []

    for lang in langs:
        matches = _matching(usable, lang)
        for kind in ("manual", "generated"):
            for t in matches:
                if t.kind == kind:
                    return t
    return None


# ---- network ----------------------------------------------------------------


class _Session(requests.Session):
    """A requests session that never waits forever."""

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", TIMEOUT)
        return super().request(*args, **kwargs)


class Captions:
    def __init__(self, proxy: Optional[str] = None):
        config = GenericProxyConfig(http_url=proxy, https_url=proxy) if proxy else None
        self._api = YouTubeTranscriptApi(proxy_config=config, http_client=_Session())

    def tracks(self, video_id: str) -> list[Track]:
        """All caption tracks: manual first, then generated. [] if none."""
        try:
            with _errors():
                listing = self._api.list(video_id)
        except YtxError as e:
            if e.code == NO_TRANSCRIPT:  # captions disabled: same as "none exist"
                return []
            raise
        return [
            Track(
                lang=t.language_code,
                name=t.language,
                kind="generated" if t.is_generated else "manual",
                source=t,
            )
            for t in listing
        ]

    def fetch(self, video_id: str, track: Track) -> Transcript:
        with _errors():
            fetched = track.source.fetch()
        return Transcript(
            video_id=video_id,
            lang=track.lang,
            kind=track.kind,
            segments=[Segment(s.start, s.duration, s.text) for s in fetched],
        )


@contextmanager
def _errors() -> Iterator[None]:
    """Translate library and network exceptions into one-line YtxErrors."""
    try:
        yield
    except (TranscriptsDisabled, NoTranscriptFound):
        raise YtxError(NO_TRANSCRIPT, "no captions available") from None
    except AgeRestricted:
        raise YtxError(UNAVAILABLE, "video is age-restricted") from None
    except VideoUnplayable as e:
        raise YtxError(UNAVAILABLE, f"video unavailable ({(e.reason or 'unplayable').rstrip('.')})") from None
    except (VideoUnavailable, InvalidVideoId):
        raise YtxError(UNAVAILABLE, "video unavailable") from None
    except (RequestBlocked, PoTokenRequired, FailedToCreateConsentCookie):
        # RequestBlocked also covers IpBlocked.
        raise YtxError(BLOCKED, "blocked by YouTube; retry later or use --proxy") from None
    except YouTubeRequestFailed as e:
        if "429" in e.reason:
            raise YtxError(BLOCKED, "rate-limited by YouTube; retry later or use --proxy") from None
        raise YtxError(NETWORK, f"request to YouTube failed ({e.reason})") from None
    except CouldNotRetrieveTranscript:
        raise YtxError(FAILED, "YouTube returned something unexpected; try upgrading ytx") from None
    except requests.Timeout:
        raise YtxError(NETWORK, "timed out talking to YouTube") from None
    except requests.RequestException as e:
        raise YtxError(NETWORK, f"network error ({type(e).__name__})") from None
