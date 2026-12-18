"""Render transcripts and track listings as text, srt, vtt or json."""

from __future__ import annotations

import json
from typing import Iterator, Sequence

from ytx.captions import Segment, Track, Transcript

FORMATS = ("text", "srt", "vtt", "json")
EXTENSIONS = {"text": "txt", "srt": "srt", "vtt": "vtt", "json": "json"}


def render(t: Transcript, fmt: str, *, timestamps: bool = False, join: bool = False) -> str:
    if fmt == "text":
        return text(t, timestamps=timestamps, join=join)
    if fmt == "srt":
        return srt(t)
    if fmt == "vtt":
        return vtt(t)
    if fmt == "json":
        return to_json(t)
    raise ValueError(fmt)


def _flat(s: str) -> str:
    """Collapse a caption's internal newlines and runs of spaces."""
    return " ".join(s.split())


def _hms(seconds: float) -> str:
    s = int(seconds)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _clock(seconds: float, sep: str) -> str:
    ms = max(0, round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def text(t: Transcript, *, timestamps: bool = False, join: bool = False) -> str:
    lines = [(s.start, _flat(s.text)) for s in t.segments]
    lines = [(start, words) for start, words in lines if words]
    if not lines:
        return ""
    if join:
        return " ".join(words for _, words in lines) + "\n"
    if timestamps:
        return "".join(f"[{_hms(start)}] {words}\n" for start, words in lines)
    return "".join(f"{words}\n" for _, words in lines)


def _cues(segments: Sequence[Segment]) -> Iterator[tuple[float, float, list[str]]]:
    """(start, end, lines) per cue. Auto-generated captions overlap, so each
    cue ends no later than the next begins."""
    kept = [s for s in segments if s.text.strip()]
    for i, s in enumerate(kept):
        end = s.start + s.duration
        if i + 1 < len(kept) and s.start < kept[i + 1].start < end:
            end = kept[i + 1].start
        lines = [" ".join(line.split()) for line in s.text.splitlines()]
        yield s.start, end, [line for line in lines if line]


def srt(t: Transcript) -> str:
    return "\n".join(
        f"{n}\n{_clock(a, ',')} --> {_clock(b, ',')}\n" + "\n".join(lines) + "\n"
        for n, (a, b, lines) in enumerate(_cues(t.segments), start=1)
    )


def _vtt_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def vtt(t: Transcript) -> str:
    cues = "\n".join(
        f"{_clock(a, '.')} --> {_clock(b, '.')}\n" + "\n".join(map(_vtt_escape, lines)) + "\n"
        for a, b, lines in _cues(t.segments)
    )
    return "WEBVTT\n\n" + cues


def to_json(t: Transcript) -> str:
    """One JSON object on one line, so several videos form JSON Lines."""
    obj = {
        "id": t.video_id,
        "lang": t.lang,
        "kind": t.kind,
        "segments": [
            {"start": round(s.start, 3), "duration": round(s.duration, 3), "text": _flat(s.text)}
            for s in t.segments
            if s.text.strip()
        ],
    }
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"


def tracks(video_id: str, items: Sequence[Track], fmt: str) -> str:
    """The --list output: aligned columns, or one JSON object."""
    if fmt == "json":
        obj = {
            "id": video_id,
            "tracks": [
                {"lang": t.lang, "kind": t.kind, "name": t.name}
                for t in items
            ],
        }
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    rows = [("LANG", "KIND", "NAME")] + [(t.lang, t.kind, t.name) for t in items]
    w0 = max(len(r[0]) for r in rows)
    w1 = max(len(r[1]) for r in rows)
    return "".join(f"{a:<{w0}}  {b:<{w1}}  {c}\n" for a, b, c in rows)
