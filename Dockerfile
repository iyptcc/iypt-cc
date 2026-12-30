FROM ghcr.io/astral-sh/uv:debian

# Setup
RUN apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y locales netcat-openbsd postgresql-client libpq-dev build-essential gettext libzbar0 poppler-utils libz-dev libjpeg-dev libfreetype6-dev libgl1 && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*


ENV LANG=en_US.UTF-8
RUN locale-gen en_US.UTF-8

# Initialize
RUN mkdir -p /data/django
WORKDIR /data/django

# The Daphne service must be able to run Python without access to /root.
ENV UV_PYTHON_INSTALL_DIR=/opt/uv/python
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin daphne
COPY pyproject.toml README.md /data/django/
RUN uv sync --extra server

ARG CI_COMMIT_SHORT_SHA
RUN mkdir -p /data/django-git && echo "$CI_COMMIT_SHORT_SHA" > /data/django-git/HEAD
COPY . /data/django/
RUN mkdir -p cc/static/admin
RUN .venv/bin/python3 manage.py collectstatic --noinput
