import logging
import os
import time
import traceback
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMessage, get_connection

_fallback_last = None  # time of the last alert sent while the cache (redis) was down


def _first_in_window(key, seconds=600):
    global _fallback_last
    try:
        return cache.add(key, 1, seconds)
    except Exception:
        # redis down is when CC fails most: one alert per process for all errors
        now = time.monotonic()
        if _fallback_last is not None and now - _fallback_last < seconds:
            return False
        _fallback_last = now
        return True


def _release(key):
    global _fallback_last
    _fallback_last = None
    try:
        cache.delete(key)
    except Exception:
        pass


class ErrorMailHandler(logging.Handler):
    """Mails ADMINS a short alert about a server error: the error type, the view and
    the lines of CC's own code it went through, nothing else. Django's own report
    carries the settings (broker password), URLs with reset tokens and form data.
    The full error is in the container log."""

    def emit(self, record):
        try:
            if not settings.ADMINS:
                return
            match = getattr(getattr(record, "request", None), "resolver_match", None)
            where = match.view_name if match else "unknown view"
            exc_type, _, tb = record.exc_info or (None, None, None)
            what = exc_type.__qualname__ if exc_type else "error"
            # one mail per error and view every 10 minutes, shared by all workers
            key = "errormail:%s.%s:%s" % (
                getattr(exc_type, "__module__", ""),
                what,
                where,
            )
            if not _first_in_window(key):
                return
            # only CC's own .py files: template and library frames can carry user data
            base = Path(settings.BASE_DIR).resolve()
            frames = [
                "  %s, line %d, in %s\n"
                % (os.path.relpath(f.filename, base), f.lineno, f.name)
                for f in (traceback.extract_tb(tb) if tb else [])
                if Path(f.filename).resolve().is_relative_to(base)
                and f.filename.endswith(".py")
                and "site-packages" not in f.filename
            ]
            message = EmailMessage(
                "%s%s in %s" % (settings.EMAIL_SUBJECT_PREFIX, what, where),
                "%s in %s\n\n%s\nThe full error is in the container log."
                % (what, where, "".join(frames)),
                settings.SERVER_EMAIL,
                [address for _, address in settings.ADMINS],
                connection=get_connection(timeout=10),
            )
            try:
                message.send()
            except Exception:
                _release(key)  # let the next error try again
        except Exception:
            self.handleError(record)  # an alert must never break the response
