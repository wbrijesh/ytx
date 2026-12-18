"""Transcribe a video's audio locally, for videos without captions.

Needs the optional extra: `uv tool install 'ytx[whisper]'`. On Apple Silicon
it uses mlx-whisper; elsewhere faster-whisper.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from typing import Callable

from ytx.captions import Segment, Transcript
from ytx.errors import BLOCKED, FAILED, NETWORK, UNAVAILABLE, YtxError

DEFAULT_MODEL = "large-v3-turbo"
INSTALL_HINT = "install it with: uv tool install 'ytx[whisper] @ git+https://github.com/wbrijesh/ytx'"


def _backend() -> str:
    try:
        import mlx_whisper  # noqa: F401

        return "mlx"
    except ImportError:
        pass
    try:
        import faster_whisper  # noqa: F401

        return "faster"
    except ImportError:
        pass
    raise YtxError(FAILED, f"--whisper needs optional dependencies; {INSTALL_HINT}")


def transcribe(video_id: str, model: str, status: Callable[[str], None], quiet: bool) -> Transcript:
    if quiet:
        # Hugging Face prints model download bars on stderr.
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    backend = _backend()
    if backend == "mlx" and shutil.which("ffmpeg") is None:
        raise YtxError(FAILED, "--whisper needs ffmpeg (brew install ffmpeg)")

    with tempfile.TemporaryDirectory(prefix="ytx-") as tmp:
        status("downloading audio")
        audio = _download(video_id, tmp)
        status(f"transcribing audio ({model}); this can take a while")
        if backend == "mlx":
            segments, lang = _mlx(audio, model)
        else:
            segments, lang = _faster(audio, model)
    return Transcript(video_id=video_id, lang=lang, kind="whisper", segments=segments)


class _QuietLogger:
    """yt-dlp logger that keeps output off the terminal; errors still raise."""

    def debug(self, msg: str) -> None: ...
    def info(self, msg: str) -> None: ...
    def warning(self, msg: str) -> None: ...
    def error(self, msg: str) -> None: ...


def _download(video_id: str, directory: str) -> str:
    try:
        import yt_dlp
        from yt_dlp.utils import DownloadError
    except ImportError:
        raise YtxError(FAILED, f"--whisper needs yt-dlp; {INSTALL_HINT}") from None

    options = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(directory, "%(id)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
            return ydl.prepare_filename(info)
    except DownloadError as e:
        raise _download_error(str(e)) from None


def _download_error(message: str) -> YtxError:
    text = message.removeprefix("ERROR: ").split("\n")[0]
    lower = text.lower()
    if "not a bot" in lower or "429" in lower or "rate" in lower:
        return YtxError(BLOCKED, "audio download blocked by YouTube; retry later")
    if any(w in lower for w in ("private", "unavailable", "removed", "age", "members-only", "not available")):
        return YtxError(UNAVAILABLE, "video unavailable")
    if any(w in lower for w in ("timed out", "connection", "resolve")):
        return YtxError(NETWORK, "network error while downloading audio")
    return YtxError(FAILED, f"audio download failed: {text}")


def _mlx(audio: str, model: str) -> tuple[list[Segment], str]:
    import mlx_whisper

    repo = model if "/" in model else f"mlx-community/whisper-{model}"
    try:
        result = mlx_whisper.transcribe(audio, path_or_hf_repo=repo, verbose=None)
    except Exception as e:  # model not found, bad audio, ...
        raise YtxError(FAILED, f"transcription failed: {e}") from None
    segments = [
        Segment(s["start"], s["end"] - s["start"], s["text"].strip()) for s in result.get("segments", [])
    ]
    return segments, result.get("language") or ""


def _faster(audio: str, model: str) -> tuple[list[Segment], str]:
    from faster_whisper import WhisperModel

    try:
        whisper = WhisperModel(model, device="auto", compute_type="default")
        parts, info = whisper.transcribe(audio, vad_filter=True)
        segments = [Segment(s.start, s.end - s.start, s.text.strip()) for s in parts]
    except Exception as e:
        raise YtxError(FAILED, f"transcription failed: {e}") from None
    return segments, info.language or ""
