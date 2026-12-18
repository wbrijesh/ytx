"""Exit statuses and the one exception type the CLI reports."""

OK = 0
FAILED = 1  # generic failure, or several videos failed for different reasons
USAGE = 2  # bad flag, or input that isn't a URL or video ID
NO_TRANSCRIPT = 3  # no transcript in the requested languages
UNAVAILABLE = 4  # private, deleted, age-restricted, region-locked
BLOCKED = 5  # blocked or rate-limited by YouTube
NETWORK = 6  # connection failed or timed out


class YtxError(Exception):
    """A failure for one video, with the exit status it maps to."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
