import json

from ytx import formats
from ytx.captions import Segment, Track, Transcript

T = Transcript("abcdefghijk", "en", "generated", [
    Segment(1.36, 1.68, "[Music]"),
    Segment(18.64, 5.0, "first line\nsecond  line"),  # overlaps the next one
    Segment(22.0, 2.5, "   "),                          # blank: dropped
    Segment(3725.5, 2.0, "a < b & c"),
])


def test_text():
    assert formats.text(T) == "[Music]\nfirst line second line\na < b & c\n"


def test_text_timestamps():
    assert formats.text(T, timestamps=True).splitlines() == [
        "[00:00:01] [Music]",
        "[00:00:18] first line second line",
        "[01:02:05] a < b & c",
    ]


def test_text_join():
    assert formats.text(T, join=True) == "[Music] first line second line a < b & c\n"


def test_empty_transcript_prints_nothing():
    assert formats.text(Transcript("x", "en", "manual", [])) == ""


def test_srt_keeps_line_breaks_and_has_no_overlap():
    assert formats.srt(T) == (
        "1\n00:00:01,360 --> 00:00:03,040\n[Music]\n"
        "\n"
        "2\n00:00:18,640 --> 00:00:23,640\nfirst line\nsecond line\n"
        "\n"
        "3\n01:02:05,500 --> 01:02:07,500\na < b & c\n"
    )


def test_srt_clamps_overlapping_cues():
    t = Transcript("x", "en", "generated", [Segment(0, 5, "a"), Segment(2, 5, "b")])
    assert "00:00:00,000 --> 00:00:02,000" in formats.srt(t)


def test_vtt_escapes_markup():
    out = formats.vtt(T)
    assert out.startswith("WEBVTT\n\n00:00:01.360 --> 00:00:03.040\n[Music]\n")
    assert "a &lt; b &amp; c" in out


def test_json_is_one_line():
    out = formats.to_json(T)
    assert out.endswith("\n") and out.count("\n") == 1
    obj = json.loads(out)
    assert obj["id"] == "abcdefghijk" and obj["kind"] == "generated"
    assert obj["segments"][1] == {"start": 18.64, "duration": 5.0, "text": "first line second line"}
    assert len(obj["segments"]) == 3


def test_track_listing_columns():
    out = formats.tracks("x", [Track("en", "English", "manual"),
                               Track("es-419", "Spanish", "generated")], "text")
    assert out.splitlines() == [
        "LANG    KIND       NAME",
        "en      manual     English",
        "es-419  generated  Spanish",
    ]
