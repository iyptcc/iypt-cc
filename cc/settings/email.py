import os

EMAIL_HOST = "smtp.gmail.com"
EMAIL_PORT = 587
EMAIL_HOST_USER = "cc@iypt.org"
# EMAIL_HOST_PASSWORD = 'secret'
try:
    from .secret_email import *  # noqa: F401,F403
except ImportError:
    pass

EMAIL_USE_TLS = True
EMAIL_TIMEOUT = 60

EMAIL_FROM = "cc@iypt.org"

# error mails (see logging.py) go to the addresses in ERROR_MAIL_TO, set on the server
ADMINS = [
    ("CC admin", a.strip())
    for a in os.environ.get("ERROR_MAIL_TO", "").split(",")
    if a.strip()
]
SERVER_EMAIL = EMAIL_FROM  # Gmail only sends as the account it logs in with
EMAIL_SUBJECT_PREFIX = "[CC] "
