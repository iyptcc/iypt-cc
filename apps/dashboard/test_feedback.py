import json
from base64 import b64encode
from io import BytesIO
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth.models import Permission, User
from django.core import mail
from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django_downloadview import temporary_media_root
from PIL import Image
from tellme.models import Feedback

from apps.account.models import ActiveUser, Attendee
from apps.printer.models import Pdf
from apps.tournament.models import Tournament


@override_settings(TELLME_FEEDBACK_EMAIL="feedback@example.org")
class FeedbackTests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="anna")
        ActiveUser.objects.create(user=self.user)
        self.client = Client(enforce_csrf_checks=True)
        self.client.get(reverse("login"))
        self.url = reverse("tellme:post_feedback")
        self.headers = {
            "HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value,
            "HTTP_X_REQUESTED_WITH": "XMLHttpRequest",
        }

    def submit(self, image=""):
        feedback = {
            "url": "https://testserver/",
            "browser": {"userAgent": "Mozilla/5.0"},
            "note": "Example",
            "img": image,
        }
        return self.client.post(
            self.url,
            urlencode({"feedback": json.dumps(feedback)}),
            content_type="application/x-www-form-urlencoded",
            **self.headers,
        )

    def test_requires_login_csrf_and_valid_ajax(self):
        self.assertEqual(self.submit().status_code, 302)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(self.url).status_code, 403)
        self.assertEqual(
            self.client.post(
                self.url, HTTP_X_CSRFTOKEN=self.headers["HTTP_X_CSRFTOKEN"]
            ).status_code,
            400,
        )
        for value in ("{}", "invalid"):
            response = self.client.post(self.url, {"feedback": value}, **self.headers)
            self.assertEqual(response.status_code, 400)
        for image in (
            "invalid",
            "data:image/png;base64,!",
            "data:image/png;base64,YQ==",
        ):
            self.assertEqual(self.submit(image).status_code, 400)
        self.assertFalse(Feedback.objects.exists())
        self.assertFalse(mail.outbox)

    @temporary_media_root()
    def test_screenshot_requires_management_permission(self):
        self.client.force_login(self.user)
        png = BytesIO()
        Image.new("RGB", (1920, 1080)).save(png, "PNG")
        image = "data:image/png;base64," + b64encode(png.getvalue()).decode()
        self.assertEqual(self.submit(image).status_code, 200)
        item = Feedback.objects.get()
        self.assertEqual(item.user, self.user)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["feedback@example.org"])
        self.assertIn(item.comment, mail.outbox[0].body)
        urls = (
            item.get_screenshot_url(),
            reverse("management:screenshot", args=[item.pk]),
        )
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
        self.user.user_permissions.add(
            Permission.objects.get(codename="app_management")
        )
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(b"".join(response.streaming_content), png.getvalue())
        item.screenshot.storage.delete(item.screenshot.name)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)

    def test_text_only_feedback_survives_notification_failure(self):
        self.client.force_login(self.user)
        with patch("tellme.mail.send_mail", side_effect=OSError):
            with self.assertLogs("apps.dashboard.feedback", level="WARNING"):
                self.assertEqual(self.submit().status_code, 200)
        item = Feedback.objects.get()
        self.assertEqual(item.comment, "Example")
        self.assertFalse(item.screenshot)
        self.user.user_permissions.add(
            Permission.objects.get(codename="app_management")
        )
        url = reverse("management:screenshot", args=[item.pk])
        self.assertNotContains(self.client.get(reverse("management:feedback")), url)
        for path in (url, item.get_screenshot_url()):
            self.assertEqual(self.client.get(path).status_code, 404)


class GradingSheetTests(TestCase):
    @temporary_media_root()
    def test_grading_sheet_allows_same_origin_embedding(self):
        tournament = Tournament.objects.create(name="Cup", slug="cup")
        tournament.grading_sheet_pdf = Pdf.objects.create(
            name="Grades",
            tournament=tournament,
            file=ContentFile(b"%PDF", name="sheet.pdf"),
        )
        tournament.save()
        user = User.objects.create(username="anna")
        user.user_permissions.add(Permission.objects.get(codename="app_virtual"))
        profile = ActiveUser.objects.create(user=user)
        profile.active = Attendee.objects.create(
            active_user=profile, tournament=tournament
        )
        profile.save()
        self.client.force_login(user)
        response = self.client.get(reverse("virtual:grading_sheet"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Frame-Options"], "SAMEORIGIN")
        self.assertIn("frame-ancestors 'self'", response["Content-Security-Policy"])
