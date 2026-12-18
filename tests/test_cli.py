"""End-to-end CLI behavior against a fake YouTube (no network)."""

import io

import pytest

from ytx.captions import Segment, Track, Transcript
from ytx.cli import exit_status, run
from ytx.errors import BLOCKED, UNAVAILABLE, YtxError

RICK = "dQw4w9WgXcQ"
SILENT = "aaaaaaaaaaa"   # no captions at all
GONE = "bbbbbbbbbbb"     # private video
LIMIT = "ccccccccccc"    # rate-limited


class FakeCaptions:
    tracks_by_video = {
        RICK: [Track("en", "English", "manual"), Track("de-DE", "German", "manual"),
               Track("en", "English (auto-generated)", "generated")],
        SILENT: [],
    }

    def tracks(self, video_id):
        if video_id == GONE:
            raise YtxError(UNAVAILABLE, "video unavailable (private video)")
        if video_id == LIMIT:
            raise YtxError(BLOCKED, "blocked by YouTube; retry later or use --proxy")
        return self.tracks_by_video[video_id]

    def fetch(self, video_id, track: Track):
        return Transcript(video_id, track.lang, track.kind,
                          [Segment(0, 1, f"{track.lang} {track.kind} one"),
                           Segment(65, 1, f"{track.lang} {track.kind} two")])


class Tty(io.StringIO):
    def isatty(self):
        return True


def ytx(*argv, stdin=None, env=None, monkeypatch=None):
    out, err = io.StringIO(), io.StringIO()
    stdin = io.StringIO(stdin) if stdin is not None else Tty()
    try:
        code = run(list(argv), stdin=stdin, stdout=out, stderr=err, captions=FakeCaptions())
    except SystemExit as e:  # argparse usage errors
        code = e.code
    return code, out.getvalue(), err.getvalue()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("YTX_LANG", raising=False)
    monkeypatch.delenv("YTX_FORMAT", raising=False)
    # argparse writes usage errors to the real sys.stderr.
    monkeypatch.setattr("sys.stderr", io.StringIO())


def test_success_prints_only_the_transcript():
    code, out, err = ytx(RICK)
    assert (code, out, err) == (0, "en manual one\nen manual two\n", "")


def test_timestamps():
    assert ytx("-t", RICK)[1] == "[00:00:00] en manual one\n[00:01:05] en manual two\n"


def test_lang_with_region_fallback():
    assert ytx("-l", "de", RICK)[1].startswith("de-DE manual")


def test_missing_language_lists_available():
    code, out, err = ytx("-l", "hi", RICK)
    assert code == 3 and out == ""
    assert err == f"ytx: {RICK}: no 'hi' track (available: en, de-DE)\n"


def test_language_priority():
    assert ytx("-l", "hi,de,en", RICK)[1].startswith("de-DE manual")


def test_verbose_explains_choice():
    assert ytx("-v", "-l", "de", RICK)[2] == f"ytx: {RICK}: using de-DE (manual)\n"


def test_translate_flag_is_gone():
    assert ytx("-T", "hi", RICK)[0] == 2


def test_no_captions_suggests_whisper():
    code, _, err = ytx(SILENT)
    assert code == 3
    assert err.endswith("no captions available; use --whisper to transcribe the audio\n")


def test_unavailable_video():
    assert ytx(GONE)[0] == 4


def test_bad_input_is_usage_error_and_names_the_input():
    code, _, err = ytx("hello")
    assert (code, err) == (2, "ytx: hello: not a YouTube video URL or ID\n")


def test_batch_continues_after_failures_and_reports_shared_code():
    code, out, err = ytx("-", stdin=f"{RICK}\n# comment\n\n{GONE}\n")
    assert code == 4
    assert "en manual one" in out and GONE in err


def test_batch_with_mixed_failures_exits_1():
    assert ytx(GONE, LIMIT, RICK)[0] == 1


def test_piped_stdin_without_arguments():
    assert ytx(stdin=f"https://youtu.be/{RICK}\n")[1].startswith("en manual one")


def test_empty_stdin_is_not_an_error():
    assert ytx(stdin="") == (0, "", "")


def test_no_input_on_a_terminal_is_usage_error():
    assert ytx()[0] == 2


def test_several_videos_get_headers_like_head():
    out = ytx(RICK, RICK)[1]
    assert out.startswith(f"==> {RICK} <==\nen manual one\n")
    assert f"\n\n==> {RICK} <==\n" in out


def test_json_lines_have_no_headers():
    lines = ytx("-f", "json", RICK, RICK)[1].splitlines()
    assert len(lines) == 2 and all(line.startswith("{") for line in lines)


def test_output_file(tmp_path):
    target = tmp_path / "sub" / "talk.srt"
    code, out, err = ytx("-f", "srt", "-o", str(target), RICK)
    assert (code, out, err) == (0, "", "")
    assert target.read_text().startswith("1\n00:00:00,000 --> ")


def test_output_dir(tmp_path):
    code, _, _ = ytx("-f", "vtt", "-d", str(tmp_path), RICK, GONE)
    assert code == 4
    assert [p.name for p in tmp_path.iterdir()] == [f"{RICK}.vtt"]


def test_list():
    out = ytx("--list", RICK)[1]
    assert out.splitlines()[0].split() == ["LANG", "KIND", "NAME"]


def test_env_defaults(monkeypatch):
    monkeypatch.setenv("YTX_LANG", "de")
    monkeypatch.setenv("YTX_FORMAT", "json")
    assert ytx(RICK)[1].startswith('{"id":"dQw4w9WgXcQ","lang":"de-DE"')


@pytest.mark.parametrize("argv", [
    ["-f", "pdf", RICK],
    ["-t", "-f", "srt", RICK],
    ["-t", "-j", RICK],
    ["-q", "-v", RICK],
    ["-o", "a", "-d", "b", RICK],
    ["-o", "a", RICK, RICK],
    ["--list", "-w", RICK],
    ["--whisper-model", "tiny", RICK],
    ["--lang", ",", RICK],
])
def test_usage_errors(argv):
    assert ytx(*argv)[0] == 2


def test_exit_status():
    assert exit_status([]) == 0
    assert exit_status([4, 4]) == 4
    assert exit_status([4, 5]) == 1


@pytest.fixture
def fake_whisper(monkeypatch):
    calls = []

    def transcribe(video_id, model, status, quiet):
        calls.append((video_id, model))
        status("transcribing audio")
        return Transcript(video_id, "en", "whisper", [Segment(0, 1, "heard it")])

    monkeypatch.setattr("ytx.whisper.transcribe", transcribe)
    return calls


def test_whisper_runs_when_there_are_no_captions(fake_whisper):
    code, out, err = ytx("-w", SILENT)
    assert (code, out, err) == (0, "heard it\n", "")  # progress is hidden off a terminal
    assert fake_whisper == [(SILENT, "large-v3-turbo")]


def test_whisper_model_flag(fake_whisper):
    ytx("-w", "--whisper-model", "tiny", SILENT)
    assert fake_whisper == [(SILENT, "tiny")]


def test_whisper_not_used_when_captions_exist(fake_whisper):
    assert ytx("-w", RICK)[1].startswith("en manual")
    assert fake_whisper == []


def test_whisper_not_used_for_a_language_the_video_isnt_spoken_in(fake_whisper):
    # Spoken language is English (generated track); whisper can't produce Hindi.
    assert ytx("-w", "-l", "hi", RICK)[0] == 3
    assert fake_whisper == []


def test_whisper_replaces_generated_captions_with_no_generated(fake_whisper):
    FakeCaptions.tracks_by_video["ddddddddddd"] = [Track("en", "English (auto)", "generated")]
    assert ytx("-w", "--no-generated", "ddddddddddd")[1] == "heard it\n"
