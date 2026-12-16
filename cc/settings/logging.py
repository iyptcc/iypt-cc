LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
        },
        # server errors (500) as a short mail to ADMINS, see email.py and cc/errormail.py
        "error_mail": {
            "level": "ERROR",
            "filters": ["require_debug_false"],
            "class": "cc.errormail.ErrorMailHandler",
        },
    },
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
        },
        # only request errors: django.security (e.g. bots with a wrong Host) stays quiet
        "django.request": {
            "handlers": ["error_mail"],
        },
    },
}
