# CC deployment

## Before cutover

- Prepare a send-only SMTP relay with STARTTLS on port 587 and sender `cc@iypt.org`. Supply `EMAIL_HOST` to **every** production Django process, including `glueweb`, `socket`, Celery and management commands. Production startup fails without it. For an IP-authorized relay omit both credentials. For an authenticated relay inject both `EMAIL_HOST_USER` and `EMAIL_HOST_PASSWORD` using the runtime secret store. Remove the old `secret_email.py` mounts. The application no longer reads them.
- Save the current deployment configuration and overrides privately. Build and test one image, record its digest and verify the revision in `/data/django-git/HEAD`. Pin all application services to that digest. Check that `IN_DOCKER` is set and `DEV_DOCKER` and `FORCE_DEBUG` are absent. Standard `cc.settings` does not import `production.py`. Check any deployment-specific settings module and its read-only mounts. Keep secrets out of the image and logs.

## Proxy and socket preflight

Keep the upstream ports private. The TLS edge must redirect HTTP to HTTPS, discard any client-supplied `X-Forwarded-Proto` and set the original scheme itself. The inner nginx must preserve that trusted value on both upstreams, even when its own connection is HTTP. See [Django proxy requirements](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header). Confirm ordinary HTTP, including Help, uploads and downloads, goes to `glueweb` with its media mount. Only `/ws` goes to Daphne.

Merge `compose.daphne.yml` after the site's Compose files. Grant UID 10001 read access to each required settings file and traversal on its parent directories. A root-owned 0600 file is insufficient. Use a per-file ACL or a dedicated read-only group. Recheck after every replacement or mode change. Keep media, backups and the Docker socket off this service.

Run the following with the candidate image in staging. Substitute the site's actual Compose paths and include all overrides. The first command uses synthetic settings. The second uses the configured entrypoint, service command and actual mounts. Check the UID, settings readability and WebSocket connection in staging before switching traffic.

```sh
docker run --rm --network none --user daphne --cap-drop ALL \
  --security-opt no-new-privileges:true "$IMAGE" .venv/bin/python3 deploy/check_daphne.py
docker compose -f docker-compose.yml -f deploy/compose.daphne.yml run --rm --no-deps socket
```

## Cutover and recovery

1. Take the previous release out of traffic and stop its workers before installing new credentials. Never pass replacement secrets to old containers.
2. When rotating credentials, coordinate the PostgreSQL role change with `DB_PASS`. Update `SECRET_KEY` on all services together. Existing sessions and signed links will expire. Revoke retired credentials at their providers and remove old settings from runtime files.
3. Recheck the settings permissions. Recreate all application services with the pinned image and fresh settings. Verify the effective configuration without printing secrets. Confirm the proxy routing, Help, generic 404s, login, CSRF-protected forms, secure session and CSRF cookies, WebSockets, uploads, downloads, feedback and delivery to a controlled mailbox.
4. Check CSP on ordinary pages and embedded grading sheets. The current policy restricts framing, objects and the base URL. It still allows the site's inline scripts. Confirm HSTS through both proxy hops. Start with the default hour and set `SECURE_HSTS_SECONDS=31536000` after confirming HTTPS for the entire host, following [Django's HSTS guidance](https://docs.djangoproject.com/en/5.2/ref/middleware/#http-strict-transport-security).
5. If verification fails, keep traffic off the failed release. Retain the new credentials and correct the configuration or use a known safe image before restoring traffic.
