"""What JARVIS writes down while it works: in its window, and in data/logs/jarvis.log.

The log says what happened and how long it took. It never contains what you wrote, said or
searched for, so you can show it to somebody who helps you.
"""

import logging
import logging.handlers
import sys
import traceback
from types import TracebackType

from backend.config.settings import Settings

_LAYOUT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_FILE_BYTES = 1_000_000
_OLD_FILES = 3
# The messages of these errors often quote the text that caused them.
_QUOTING_ERRORS = (ValueError, LookupError, TypeError, AssertionError)


class PrivateFormatter(logging.Formatter):
    """Shows where an error happened, but not the text that caused it."""

    def formatException(self, info: tuple[type, BaseException, TracebackType | None]) -> str:  # noqa: N802
        parts: list[str] = []
        error: BaseException | None = info[1]
        seen: set[int] = set()
        while error is not None and id(error) not in seen:
            seen.add(id(error))
            private = isinstance(error, _QUOTING_ERRORS)
            what = "(message left out, it may quote you)" if private else str(error)
            frames = "".join(traceback.format_tb(error.__traceback__))
            parts.insert(0, f"{frames}{type(error).__name__}: {what}")
            error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        return "\n\nThis led to:\n".join(parts)


def set_up_logs(settings: Settings) -> None:
    """Called once, when the server starts."""
    handlers: list[logging.Handler] = []
    if sys.stderr:  # There is none if JARVIS was started without a window.
        handlers.append(logging.StreamHandler())
    try:
        settings.log_file.parent.mkdir(exist_ok=True)
        # A full file is renamed, and the oldest is deleted, so the log never fills the disk.
        file = logging.handlers.RotatingFileHandler(
            settings.log_file, maxBytes=_FILE_BYTES, backupCount=_OLD_FILES, encoding="utf-8"
        )
        handlers.append(file)
        problem = None
    except OSError as error:
        problem = error
    for handler in handlers:
        handler.setFormatter(PrivateFormatter(_LAYOUT))
    logging.basicConfig(handlers=handlers, level=logging.WARNING, force=True)
    for name in ("backend", "uvicorn"):
        logging.getLogger(name).setLevel(settings.log_level)
    if problem:
        logging.getLogger(__name__).warning("Cannot write the log file: %s", problem)
