from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import path

import cc.errormail


def boom(request, token):
    raise ValueError(token)  # the message carries request data


def bang(request):
    raise KeyError("x")


urlpatterns = [
    path("boom/<token>/", boom, name="boom"),
    path("bang/", bang, name="bang"),
]


@override_settings(
    ROOT_URLCONF=__name__,
    ADMINS=[("CC admin", "admin@example.org")],
    DEBUG=False,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class ErrorMailTests(TestCase):

    def setUp(self):
        cache.clear()
        cc.errormail._fallback_last = None

    def crash(self):
        client = Client(raise_request_exception=False)
        response = client.get(
            "/boom/reset-token/?key=activation", HTTP_REFERER="https://x/?r=referer"
        )
        self.assertEqual(response.status_code, 500)

    def test_alert_names_the_view_and_leaves_out_request_data(self):
        self.crash()
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ["admin@example.org"])
        self.assertEqual(sent.subject, "[CC] ValueError in boom")
        self.assertIn("apps/dashboard/test_errormail.py, line", sent.body)
        self.assertNotIn("site-packages", sent.body)  # only CC's own code
        text = sent.subject + sent.body
        for secret in ("reset-token", "activation", "referer"):
            self.assertNotIn(secret, text)

    def test_same_error_mails_once(self):
        self.crash()
        self.crash()
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(ADMINS=[])
    def test_nothing_without_admins(self):
        self.crash()
        self.assertEqual(len(mail.outbox), 0)

    def test_failed_send_lets_the_next_error_try_again(self):
        with mock.patch(
            "cc.errormail.EmailMessage.send", side_effect=OSError, autospec=True
        ):
            self.crash()
        self.crash()
        self.assertEqual(len(mail.outbox), 1)

    def test_alert_is_sent_once_while_the_cache_is_down(self):
        client = Client(raise_request_exception=False)
        with mock.patch.object(cache, "add", side_effect=ConnectionError):
            self.crash()
            self.crash()
            client.get("/bang/")  # another error in another view
        self.assertEqual(len(mail.outbox), 1)
