"""Run inside the isolated CI image as the socket service user."""

import os
import subprocess
import time
from http.client import HTTPConnection

if os.geteuid() != 10001:
    raise SystemExit("Run the check as the daphne user (UID 10001)")

env = {
    "IN_DOCKER": "1",
    "ALLOWED_HOSTS": '["127.0.0.1"]',
    "SECRET_KEY": "ci-only",
    "MM_TOKEN": "",
    "EMAIL_HOST": "localhost",
    "CELERY_REDIS_SERVICE": "localhost",
    "CELERY_REDIS_PORT": "6379",
    "CELERY_REDIS_DB": "0",
}
cmd = [
    ".venv/bin/daphne",
    "-b",
    "127.0.0.1",
    "-p",
    "8000",
    "--proxy-headers",
    "--access-log",
    "-",
    "cc.asgi:application",
]
with subprocess.Popen(cmd, env=env) as server:
    try:
        deadline = time.monotonic() + 30
        while server.poll() is None and time.monotonic() < deadline:
            conn = HTTPConnection("127.0.0.1", 8000, timeout=5)
            try:
                # This redirect exercises Django middleware without a database.
                conn.request(
                    "GET", "/robots.txt", headers={"X-Forwarded-Proto": "https"}
                )
                response = conn.getresponse()
                assert response.status == 301, response.status
                assert response.headers["Location"] == "/static/robots.txt"
                assert response.headers["Strict-Transport-Security"] == "max-age=3600"
                assert response.headers["Content-Security-Policy"]
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
            finally:
                conn.close()
        else:
            raise SystemExit("Daphne failed to start")
    finally:
        server.terminate()
