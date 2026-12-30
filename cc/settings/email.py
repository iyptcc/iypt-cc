import os

from django.core.exceptions import ImproperlyConfigured

EMAIL_FROM = "cc@iypt.org"
DEFAULT_FROM_EMAIL = EMAIL_FROM

# Never import the old mailbox app password, even when a mount is left behind.
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
if not EMAIL_HOST and (
    ("IN_DOCKER" in os.environ and "DEV_DOCKER" not in os.environ)
    or EMAIL_HOST_USER
    or EMAIL_HOST_PASSWORD
):
    raise ImproperlyConfigured("Set EMAIL_HOST to the send-only SMTP relay")
if bool(EMAIL_HOST_USER) != bool(EMAIL_HOST_PASSWORD):
    raise ImproperlyConfigured("Set both SMTP credentials or neither")

EMAIL_PORT = 587
EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 60

# error mails (see logging.py) go to the addresses in ERROR_MAIL_TO, set on the server
ADMINS = [
    ("CC admin", a.strip())
    for a in os.environ.get("ERROR_MAIL_TO", "").split(",")
    if a.strip()
]
SERVER_EMAIL = EMAIL_FROM
EMAIL_SUBJECT_PREFIX = "[CC] "
