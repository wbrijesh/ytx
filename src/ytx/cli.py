"""ytx - print the transcript of a YouTube video.

Transcripts go to stdout; errors and progress go to stderr. Nothing is
printed on success beyond the transcript itself.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import tempfile
from pathlib import Path
from typing import Iterable, Optional, Sequence, TextIO

from ytx import __version__, formats
from ytx.captions import Captions, Transcript, choose, same_language, spoken_language
from ytx.errors import FAILED, NO_TRANSCRIPT, OK, USAGE, YtxError
from ytx.videoid import parse_video_id

PROG = "ytx"

USAGE_TEXT = f"""\
{PROG} [options] [video ...]
       {PROG} [options] -            read videos from stdin, one per line
       {PROG} --list [-f json] video ...\
"""

DESCRIPTION = """\
Print the transcript of each YouTube video to standard output. A video is a
URL (watch, youtu.be, shorts, embed, live) or a bare 11-character video ID.
With no video arguments and stdin not a terminal, videos are read from stdin.

By default the captions in the video's spoken language are used, preferring
ones uploaded by the creator over YouTube's auto-generated ones.\
"""

EPILOG = """\
track selection order:
  for each language in --lang (default: the spoken language):
    1. captions uploaded by the creator
    2. auto-generated captions            (skipped with --no-generated)
  3. if --whisper: local transcription of the audio

environment:
  YTX_LANG       default for --lang
  YTX_FORMAT     default for --format
  HTTPS_PROXY    used when --proxy is not given

exit status:
  0  success                      4  video unavailable
  1  failure, or mixed failures   5  blocked or rate-limited by YouTube
  2  usage error                  6  network error
  3  no transcript in the requested languages

examples:
  ytx https://youtu.be/dQw4w9WgXcQ
  ytx -t VIDEO | grep -i kubernetes
  ytx -j VIDEO | llm "summarize this"
  ytx -f srt -o talk.srt VIDEO
  yt-dlp --flat-playlist --print id PLAYLIST_URL | ytx -d out/\
"""


# ---- argument parsing --------------------------------------------------------


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # GNU-style: "ytx: message" + hint, exit 2
        self.exit(USAGE, f"{PROG}: {message}\nTry '{PROG} --help' for more information.\n")


def _langs(value: str) -> list[str]:
    langs = [v.strip() for v in value.split(",") if v.strip()]
    if not langs:
        raise argparse.ArgumentTypeError("expected language codes, e.g. en or en,hi")
    return langs


def build_parser() -> argparse.ArgumentParser:
    p = _Parser(
        prog=PROG,
        usage=USAGE_TEXT,
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        add_help=False,
    )
    p.add_argument("videos", nargs="*", metavar="video", help="URL or video ID; '-' reads from stdin")

    g = p.add_argument_group("track selection")
    g.add_argument("-l", "--lang", metavar="LANGS", type=_langs,
                   help="comma-separated languages in priority order, e.g. en,hi")
    g.add_argument("--no-generated", action="store_true",
                   help="never use auto-generated captions")
    g.add_argument("-w", "--whisper", action="store_true",
                   help="if the video has no captions, transcribe its audio locally")
    g.add_argument("--whisper-model", metavar="MODEL",
                   help="whisper model (default: large-v3-turbo)")

    g = p.add_argument_group("output")
    g.add_argument("-f", "--format", metavar="FMT",
                   help="text (default), srt, vtt or json")
    g.add_argument("-t", "--timestamps", action="store_true",
                   help="in text format, prefix each line with [hh:mm:ss]")
    g.add_argument("-j", "--join", action="store_true",
                   help="in text format, join everything into one paragraph")
    g.add_argument("-o", "--output", metavar="FILE",
                   help="write to FILE instead of stdout (one video only)")
    g.add_argument("-d", "--dir", metavar="DIR",
                   help="write each video to DIR/<id>.<ext>")

    g = p.add_argument_group("query")
    g.add_argument("--list", action="store_true",
                   help="list the available caption tracks instead of fetching")

    g = p.add_argument_group("general")
    g.add_argument("--proxy", metavar="URL", help="HTTP(S) proxy; HTTPS_PROXY is also honored")
    g.add_argument("-q", "--quiet", action="store_true", help="print errors only, no warnings or progress")
    g.add_argument("-v", "--verbose", action="store_true", help="explain decisions on stderr")
    g.add_argument("-h", "--help", action="help", help="show this help and exit")
    g.add_argument("-V", "--version", action="version", version=f"{PROG} {__version__}",
                   help="show the version and exit")
    return p


def _check(p: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """Fill defaults from the environment and reject flag combinations that
    don't make sense, so mistakes fail loudly instead of being ignored."""
    if args.format is None:
        args.format = os.environ.get("YTX_FORMAT") or "text"
        if args.format not in formats.FORMATS:
            p.error(f"YTX_FORMAT: invalid format '{args.format}' (choose from {', '.join(formats.FORMATS)})")
    elif args.format not in formats.FORMATS:
        p.error(f"invalid format '{args.format}' (choose from {', '.join(formats.FORMATS)})")

    if args.lang is None and os.environ.get("YTX_LANG"):
        try:
            args.lang = _langs(os.environ["YTX_LANG"])
        except argparse.ArgumentTypeError:
            p.error("YTX_LANG: expected language codes, e.g. en or en,hi")

    if args.quiet and args.verbose:
        p.error("-q and -v can't be used together")
    for flag, used in (("-t", args.timestamps), ("-j", args.join)):
        if used and args.format != "text" and not args.list:
            p.error(f"{flag} only applies to --format text")
    if args.timestamps and args.join:
        p.error("-t and -j can't be used together")
    if args.output and args.dir:
        p.error("-o and -d can't be used together")
    if args.list:
        for flag, used in (("-t", args.timestamps), ("-j", args.join), ("-w", args.whisper), ("-d", args.dir)):
            if used:
                p.error(f"{flag} can't be used with --list")
        if args.format not in ("text", "json"):
            p.error("--list supports --format text or json")
    if args.whisper_model and not args.whisper:
        p.error("--whisper-model needs --whisper")


# ---- messages ----------------------------------------------------------------


class Log:
    def __init__(self, quiet: bool, verbose: bool, stream: TextIO = sys.stderr):
        self.quiet, self.verbose, self.stream = quiet, verbose, stream

    def _write(self, label: str, msg: str) -> None:
        self.stream.write(f"{PROG}: {label}: {msg}\n" if label else f"{PROG}: {msg}\n")
        self.stream.flush()

    def error(self, label: str, msg: str) -> None:
        self._write(label, msg)

    def info(self, label: str, msg: str) -> None:
        if self.verbose:
            self._write(label, msg)

    def progress(self, label: str, msg: str) -> None:
        """Status for slow work, shown only to a person watching a terminal."""
        if self.verbose or (not self.quiet and self.stream.isatty()):
            self._write(label, msg + "...")


# ---- inputs and outputs --------------------------------------------------------


def _read_lines(stream: TextIO) -> list[str]:
    lines = (line.strip() for line in stream)
    return [line for line in lines if line and not line.startswith("#")]


def gather_inputs(videos: Sequence[str], stdin: TextIO) -> Optional[list[str]]:
    """Expand '-' (or no arguments with piped stdin) into stdin's lines.
    None means there is nothing to read."""
    if not videos:
        return None if stdin.isatty() else _read_lines(stdin)
    out: list[str] = []
    for v in videos:
        if v == "-":
            out.extend(_read_lines(stdin))
        else:
            out.append(v)
    return out


def write_atomic(path: Path, data: str) -> None:
    """Write via a temp file and rename, so a failed run never leaves a
    truncated transcript behind."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(data)
            os.replace(tmp, path)
        except BaseException:
            os.unlink(tmp)
            raise
    except OSError as e:
        raise YtxError(FAILED, f"can't write {path}: {e.strerror or e}") from None


# ---- the work ------------------------------------------------------------------


def get_transcript(video_id: str, args: argparse.Namespace, captions: Captions, log: Log) -> Transcript:
    tracks = captions.tracks(video_id)
    langs = args.lang or []
    track = choose(tracks, langs, allow_generated=not args.no_generated)
    if track:
        log.info(video_id, f"using {track.lang} ({track.kind})")
        return captions.fetch(video_id, track)

    if args.whisper and _whisper_can_help(tracks, langs):
        from ytx import whisper

        model = args.whisper_model or whisper.DEFAULT_MODEL
        log.info(video_id, f"no usable captions; transcribing audio with whisper ({model})")
        return whisper.transcribe(
            video_id, model, status=lambda m: log.progress(video_id, m), quiet=args.quiet
        )
    raise YtxError(NO_TRANSCRIPT, _no_track_message(tracks, langs, args))


def _whisper_can_help(tracks, langs) -> bool:
    """Whisper transcribes the spoken language. If captions show the video
    is spoken in a language that wasn't asked for, it can't help."""
    spoken = next((t.lang for t in tracks if t.kind == "generated"), None)
    return spoken is None or not langs or any(same_language(spoken, lang) for lang in langs)


def _no_track_message(tracks, langs, args) -> str:
    if not tracks:
        return "no captions available" + ("" if args.whisper else "; use --whisper to transcribe the audio")
    available = ", ".join(dict.fromkeys(t.lang for t in tracks))
    if not langs:
        spoken = spoken_language(tracks)
        return f"no manual captions in the spoken language '{spoken}' (available: {available})"
    wanted = ",".join(langs)
    return f"no '{wanted}' track (available: {available})"


def exit_status(codes: Iterable[int]) -> int:
    """0 if nothing failed; the shared code if all failures agree; else 1."""
    distinct = set(codes)
    if not distinct:
        return OK
    return distinct.pop() if len(distinct) == 1 else FAILED


def run(argv: Optional[Sequence[str]] = None, *, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout,
        stderr: TextIO = sys.stderr, captions: Optional[Captions] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _check(parser, args)
    log = Log(args.quiet, args.verbose, stderr)

    inputs = gather_inputs(args.videos, stdin)
    if inputs is None:
        parser.error("no video given")
    if not inputs:
        return OK  # empty stdin: nothing to do, nothing failed
    if args.output and args.output != "-" and len(inputs) > 1:
        parser.error("-o takes one video; use -d DIR for several")

    captions = captions or Captions(proxy=args.proxy)
    several = len(inputs) > 1
    to_stdout = not args.dir and (not args.output or args.output == "-")
    failures: list[int] = []
    printed = 0

    for raw in inputs:
        label = raw
        try:
            video_id = parse_video_id(raw)
            label = video_id
            if args.list:
                data = formats.tracks(video_id, captions.tracks(video_id), args.format)
            else:
                transcript = get_transcript(video_id, args, captions, log)
                data = formats.render(transcript, args.format, timestamps=args.timestamps, join=args.join)

            if args.dir:
                write_atomic(Path(args.dir) / f"{video_id}.{formats.EXTENSIONS[args.format]}", data)
            elif not to_stdout:
                write_atomic(Path(args.output), data)
            else:
                # Several videos on stdout: JSON is already one line each;
                # otherwise separate them with headers, like head(1).
                if several and args.format != "json":
                    stdout.write(("\n" if printed else "") + f"==> {video_id} <==\n")
                stdout.write(data)
                stdout.flush()
                printed += 1
        except YtxError as e:
            log.error(label, e.message)
            failures.append(e.code)

    return exit_status(failures)


def main() -> int:
    # Behave like other Unix tools in pipelines: `ytx VIDEO | head` should end
    # quietly, not with a BrokenPipeError traceback.
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    try:
        return run()
    except KeyboardInterrupt:
        sys.stderr.write("\n")
        return 130
