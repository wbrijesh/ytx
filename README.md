# ytx

Print the transcript of a YouTube video.

```console
$ ytx https://youtu.be/dQw4w9WgXcQ
♪ We're no strangers to love ♪
♪ You know the rules and so do I ♪
...
```

`ytx` does one thing: it turns a video into text on standard output. It is
quiet on success, never prompts, and is meant to be piped into other tools.

## Install

```console
brew install wbrijesh/tools/ytx
```

Or from source, with [uv](https://docs.astral.sh/uv/):

```console
uv tool install git+https://github.com/wbrijesh/ytx
```

To transcribe videos that have no captions (`-w`), install the optional
Whisper support instead. It is several hundred MB and needs `ffmpeg`:

```console
uv tool install 'ytx[whisper] @ git+https://github.com/wbrijesh/ytx'
```

## Usage

```
ytx [options] [video ...]
ytx [options] -               read videos from stdin, one per line
ytx --list [-f json] video ...
```

A video is a URL (`watch`, `youtu.be`, `shorts`, `embed`, `live`) or a bare
11-character video ID. With no video arguments and stdin not a terminal,
videos are read from stdin; blank lines and `#` comments are skipped.

### Options

| Option | |
|---|---|
| `-l`, `--lang LANGS` | Comma-separated languages in priority order, e.g. `en,hi`. Default: the spoken language. `de` also matches `de-DE`. |
| `--no-generated` | Never use auto-generated captions. |
| `-w`, `--whisper` | If the video has no usable captions, download the audio and transcribe it locally. |
| `--whisper-model MODEL` | Whisper model (default `large-v3-turbo`). |
| `-f`, `--format FMT` | `text` (default), `srt`, `vtt` or `json`. |
| `-t`, `--timestamps` | In text format, prefix each line with `[hh:mm:ss]`. |
| `-j`, `--join` | In text format, join everything into one paragraph. |
| `-o`, `--output FILE` | Write to `FILE` instead of stdout (one video only). |
| `-d`, `--dir DIR` | Write each video to `DIR/<id>.<ext>`. |
| `--list` | List the available caption tracks instead of fetching. |
| `--proxy URL` | HTTP(S) proxy. `HTTPS_PROXY` is also honored. |
| `-q`, `--quiet` | Print errors only. |
| `-v`, `--verbose` | Explain decisions on stderr, e.g. which track was used. |
| `-h`, `--help` / `-V`, `--version` | |

### How a track is chosen

```
for each language in --lang (default: the spoken language):
    1. captions uploaded by the creator
    2. auto-generated captions          (skipped with --no-generated)
3. if --whisper: local transcription of the audio
otherwise: exit 3, naming the languages that are available
```

The spoken language is the language of YouTube's auto-generated track. Whisper
transcribes the spoken language, so `-w` is not used when the captions show
the video is spoken in a language you didn't ask for.

### Output

- **text**: one caption per line. With several videos on stdout, each is
  preceded by a `==> ID <==` header, as `head(1)` does.
- **srt**, **vtt**: subtitle files. Overlapping auto-generated cues are
  trimmed so each ends when the next begins.
- **json**: one object per video, on one line (JSON Lines):
  ```json
  {"id":"dQw4w9WgXcQ","lang":"en","kind":"manual","segments":[{"start":18.64,"duration":3.24,"text":"♪ We're no strangers to love ♪"}]}
  ```
  `kind` is `manual`, `generated` or `whisper`.
- **--list**: aligned `LANG KIND NAME` columns, or with `-f json` one object
  per video with a `tracks` array.

Files are written atomically: a failed run never leaves a partial file.

### Environment

| Variable | |
|---|---|
| `YTX_LANG` | Default for `--lang`. |
| `YTX_FORMAT` | Default for `--format`. |
| `HTTPS_PROXY` | Used when `--proxy` is not given. |

### Exit status

| Code | Meaning |
|---|---|
| 0 | Every video succeeded. |
| 1 | Failure, or several videos failed for different reasons. |
| 2 | Usage error: a bad flag, or input that isn't a URL or video ID. |
| 3 | No transcript in the requested languages. |
| 4 | Video unavailable: private, deleted, age-restricted, region-locked. |
| 5 | Blocked or rate-limited by YouTube. Retry later or use `--proxy`. |
| 6 | Network error. |

With several videos, a failure doesn't stop the rest. Each is reported on
stderr as `ytx: ID: message`; if they all failed for the same reason, that
reason's code is the exit status.

## Examples

```console
$ ytx -t VIDEO | grep -i kubernetes          # where is a topic mentioned?
$ ytx -j VIDEO | llm "summarize this"        # feed an LLM
$ ytx VIDEO | wc -w                          # word count
$ ytx -f srt -o talk.srt VIDEO               # subtitle file
$ ytx --list VIDEO                           # what languages exist?
$ ytx -l hi,en VIDEO                         # Hindi if there is one, else English
$ ytx -d out/ < videos.txt                   # a batch, one file per video
$ yt-dlp --flat-playlist --print id PLAYLIST_URL | ytx -d out/   # a playlist
$ ytx -f json VIDEO | jq '.segments | length'
```

## Limitations

- `ytx` reads captions through YouTube's internal endpoints, which change from
  time to time. If it starts failing, upgrade it.
- YouTube blocks requests from most cloud and datacenter IPs. Run it from a
  home connection or use `--proxy` with a residential proxy.

## Development

```console
uv sync                    # or: uv sync --extra whisper
uv run pytest
uv run ytx --help
man ./man/ytx.1
```
