import os
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.management.system import get_environ
from cc.settings import base, email


class ErrorPageTests(TestCase):
    @override_settings(DEBUG=False)
    def test_missing_routes_and_objects_have_generic_errors(self):
        for path in ("/dashboard/unknown-page/", "/unknown-tournament/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, "Page not found", status_code=404)
                self.assertNotIn("exception", response.context)
                for detail in ("URLResolver", "URLPattern", "No Tournament matches"):
                    self.assertNotContains(response, detail, status_code=404)


class SecurityTests(TestCase):
    def test_content_policy(self):
        response = self.client.get(reverse("login"))
        policy = response["Content-Security-Policy"]
        self.assertIn("base-uri 'none'", policy)
        self.assertIn("frame-ancestors 'none'", policy)

    @patch.dict(
        os.environ,
        MM_TOKEN="private",
        EMAIL_HOST_PASSWORD="private",
        GLITCHTIP_DSN="private",
        SENTRY_DSN_KEY="private",
        clear=True,
    )
    def test_system_page_masks_credentials(self):
        self.assertNotIn("private", dict(get_environ()).values())

    @patch.dict(os.environ, IN_DOCKER="1", SECRET_KEY="fixture", clear=True)
    def test_https_behind_proxy(self):
        with patch.object(sys, "path", sys.path.copy()):
            config = runpy.run_path(base.__file__)
        with self.settings(
            **{
                k: v
                for k, v in config.items()
                if k.startswith(("SECURE_", "SESSION_COOKIE_", "CSRF_COOKIE_"))
            }
        ):
            response = self.client.get(reverse("login"), HTTP_X_FORWARDED_PROTO="https")
            self.assertEqual(response["Strict-Transport-Security"], "max-age=3600")
            self.assertTrue(response.cookies["csrftoken"]["secure"])
            session = self.client.get(
                "/dashboard/menu/open/1", HTTP_X_FORWARDED_PROTO="https"
            )
            self.assertTrue(session.cookies["sessionid"]["secure"])
            self.assertNotIn(
                "Strict-Transport-Security", self.client.get(reverse("login"))
            )


class MailSettingsTests(SimpleTestCase):
    def configure(self, **env):
        legacy = SimpleNamespace(EMAIL_HOST_PASSWORD="old-mailbox-password")
        with (
            patch.dict(sys.modules, {"cc.settings.secret_email": legacy}),
            patch.dict(os.environ, IN_DOCKER="1", clear=True, **env),
        ):
            return runpy.run_path(email.__file__, run_name=email.__name__)

    def test_send_only_relay_never_inherits_mailbox_password(self):
        relay = self.configure(EMAIL_HOST="relay.example.org")
        self.assertEqual(relay["EMAIL_HOST_PASSWORD"], "")
        self.assertEqual(relay["EMAIL_HOST_USER"], "")
        self.assertEqual(relay["EMAIL_PORT"], 587)
        self.assertTrue(relay["EMAIL_USE_TLS"])
        relay = self.configure(
            EMAIL_HOST="relay.example.org",
            EMAIL_HOST_USER="sender",
            EMAIL_HOST_PASSWORD="new",
        )
        self.assertEqual(relay["EMAIL_HOST_PASSWORD"], "new")
        self.assertEqual(relay["EMAIL_HOST_USER"], "sender")

    def test_incomplete_production_mail_config_fails_at_startup(self):
        for env in (
            {},
            {"EMAIL_HOST_PASSWORD": "new"},
            {"EMAIL_HOST": "relay.example.org", "EMAIL_HOST_USER": "sender"},
            {"EMAIL_HOST": "relay.example.org", "EMAIL_HOST_PASSWORD": "new"},
        ):
            with self.subTest(env=env), self.assertRaises(ImproperlyConfigured):
                self.configure(**env)
