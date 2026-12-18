"""Turn a URL or bare ID into an 11-character YouTube video ID."""

import re
from urllib.parse import parse_qs, urlsplit

from ytx.errors import USAGE, YtxError

_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_HOSTS = {"youtube.com", "youtube-nocookie.com"}
# Path forms like /shorts/ID, /embed/ID, /live/ID.
_PATH_KINDS = {"shorts", "embed", "live", "v", "e"}


def parse_video_id(text: str) -> str:
    text = text.strip()
    if _ID.fullmatch(text):
        return text

    url = text if "://" in text else "https://" + text
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        host = ""

    candidate = ""
    if host in _SHORT_HOSTS:
        candidate = parts.path.strip("/").split("/")[0]
    elif host.removeprefix("www.").removeprefix("m.").removeprefix("music.") in _HOSTS:
        segments = [s for s in parts.path.split("/") if s]
        if segments[:1] == ["watch"]:
            candidate = parse_qs(parts.query).get("v", [""])[0]
        elif len(segments) >= 2 and segments[0] in _PATH_KINDS:
            candidate = segments[1]

    if _ID.fullmatch(candidate):
        return candidate
    raise YtxError(USAGE, "not a YouTube video URL or ID")
