from unittest import mock

from django.contrib.auth.models import User
from django.core import mail, signing
from django.test import TestCase
from django.urls import reverse

from apps.account.models import ActiveUser, Attendee
from apps.account.views import EMAIL_CHANGE_SALT, _email_digest
from apps.bank.models import Account, Payment
from apps.printer import context_generator
from apps.printer.models import DefaultTemplate, Pdf, Template
from apps.tournament.models import Tournament


class EmailChangeTests(TestCase):

    def setUp(self):
        self.user = User.objects.create(
            username="anna", first_name="Anna", email="old@example.org"
        )
        self.user.set_password("secret")
        self.user.save()
        ActiveUser.objects.create(user=self.user)
        self.client.force_login(self.user)

    def request_change(self, email, password="secret"):
        self.client.post(
            reverse("account:profile"),
            {"_email": "1", "email": email, "password": password},
        )
        return mail.outbox[-1] if mail.outbox else None

    def open_link(self, sent):
        link = next(w for w in sent.body.split() if "/profile/email/" in w)
        self.assertTrue(link.startswith("https://"))
        path = link[link.index("/account/") :]
        before = User.objects.get(pk=self.user.pk).email
        # opening the link only asks; only the confirm button changes the address
        self.client.get(path)
        self.assertEqual(User.objects.get(pk=self.user.pk).email, before)
        self.client.post(path)
        self.user.refresh_from_db()

    def test_change_needs_the_link_from_the_new_address(self):
        sent = self.request_change("new@example.org")
        self.assertEqual(sent.to, ["new@example.org"])
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "old@example.org")

        page = self.client.get(
            next(w for w in sent.body.split() if "/profile/email/" in w).split(
                "testserver"
            )[-1]
        )
        self.assertContains(page, "new@example.org")
        # neither the mail nor the token in its link name the account or the old address
        token = sent.body.split("/profile/email/")[1].split("/")[0]
        payload = str(signing.loads(token, salt=EMAIL_CHANGE_SALT))
        for private in ("old@example.org", "anna", "Anna"):
            self.assertNotIn(private, sent.body.replace(token, ""))
            self.assertNotIn(private, payload)

        self.open_link(sent)
        self.assertEqual(self.user.email, "new@example.org")
        notice = mail.outbox[-1]
        self.assertEqual(notice.to, ["old@example.org"])
        self.assertNotIn("new@example.org", notice.body)

    def test_unsendable_address_is_explained(self):
        with mock.patch(
            "apps.account.views.send_mail",
            side_effect=UnicodeEncodeError("ascii", "x", 0, 1, ""),
        ):
            response = self.client.post(
                reverse("account:profile"),
                {"_email": "1", "email": "new@example.org", "password": "secret"},
                follow=True,
            )
        self.assertContains(response, "could not be sent to new@example.org")

    def test_current_address_is_refused(self):
        self.assertIsNone(self.request_change("old@example.org"))
        self.assertIsNone(self.request_change("old@EXAMPLE.ORG"))

    def test_non_ascii_address_is_refused(self):
        self.assertIsNone(self.request_change("anna@stra\u00dfe.example"))

    def test_malformed_old_address_does_not_break_the_change(self):
        User.objects.filter(pk=self.user.pk).update(email="<>")
        sent = self.request_change("new@example.org")
        # the SMTP backend raises TypeError on such an address; the test backend does not
        with mock.patch("apps.account.views.send_mail", side_effect=TypeError):
            self.open_link(sent)
        self.assertEqual(self.user.email, "new@example.org")

    def test_password_with_spaces_is_accepted(self):
        self.user.set_password(" secret ")
        self.user.save()
        self.client.force_login(self.user)
        self.assertIsNotNone(
            self.request_change("new@example.org", password=" secret ")
        )

    def test_mail_server_failure_is_explained(self):
        with mock.patch("apps.account.views.send_mail", side_effect=OSError):
            response = self.client.post(
                reverse("account:profile"),
                {"_email": "1", "email": "new@example.org", "password": "secret"},
                follow=True,
            )
        self.assertContains(response, "The mail server did not respond")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "old@example.org")

    def test_wrong_password_sends_nothing(self):
        self.assertIsNone(self.request_change("new@example.org", password="guess"))

    def test_a_link_works_only_once(self):
        first = self.request_change("a@example.org")
        second = self.request_change("b@example.org")
        self.open_link(second)
        self.open_link(first)
        self.assertEqual(self.user.email, "b@example.org")
        self.open_link(second)
        self.assertEqual(self.user.email, "b@example.org")

    def test_tampered_link_changes_nothing(self):
        token = signing.dumps(
            {
                "user": self.user.pk,
                "email": "x@example.org",
                "old": _email_digest("old@example.org"),
            },
            salt="other",
        )
        self.client.post(reverse("account:confirm_email", args=[token]))
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "old@example.org")

    def test_link_of_another_account_changes_nothing(self):
        # same address as anna, so only the user id tells the accounts apart
        other = User.objects.create(username="bob", email="old@example.org")
        token = signing.dumps(
            {
                "user": other.pk,
                "email": "x@example.org",
                "old": _email_digest("old@example.org"),
            },
            salt=EMAIL_CHANGE_SALT,
        )
        self.client.post(reverse("account:confirm_email", args=[token]))
        self.user.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(self.user.email, "old@example.org")
        self.assertEqual(other.email, "old@example.org")

    def test_profile_page_shows_the_form(self):
        response = self.client.get(reverse("account:profile"))
        self.assertContains(response, 'name="_email"')
        self.assertContains(response, "old@example.org")


class InvoiceTests(TestCase):

    def setUp(self):
        self.trn = Tournament.objects.create(name="Test Cup", slug="test-cup")
        self.user = User.objects.create(
            username="tina", first_name="Tina", last_name="Manager"
        )
        profile = ActiveUser.objects.create(user=self.user)
        self.attendee = Attendee.objects.create(
            active_user=profile, tournament=self.trn
        )
        profile.active = self.attendee
        profile.save()
        self.client.force_login(self.user)

        organisers = Account.objects.create(
            name="Organisers", address="IYPT\n1 Main Street"
        )
        self.account = Account.objects.create(
            name="Team Austria", address="Team Austria\n2 Side Street"
        )
        self.account.owners.add(self.attendee)
        Payment.objects.create(
            sender=self.account,
            receiver=organisers,
            created_by=self.attendee,
            amount=1500,
            reference="Team fee for Austria",
        )
        self.url = reverse("account:invoice_account", args=[self.account.id])
        self.account_page = reverse("account:list_account", args=[self.account.id])

    def add_invoice_template(self):
        template = Template.objects.create(
            tournament=self.trn, name="Invoice", type=Template.INVOICE
        )
        DefaultTemplate.objects.create(
            tournament=self.trn, template=template, type=Template.INVOICE
        )
        return template

    def test_invoice_is_addressed_to_the_receiving_account(self):
        context = context_generator.invoice(self.account, self.attendee)
        self.assertEqual(context["receiver_address"], "IYPT\n1 Main Street")
        self.assertEqual(context["sender_address"], "Team Austria\n2 Side Street")
        self.assertEqual(context["total"], 1500)
        self.assertEqual(context["payments"][0]["reference"], "Team fee for Austria")

    def test_generating_an_invoice_starts_the_pdf(self):
        template = self.add_invoice_template()
        with mock.patch("apps.account.views.render_to_pdf") as render:
            render.delay.return_value.id = "task-1"
            response = self.client.get(self.url)
        self.assertRedirects(response, self.account_page, fetch_redirect_response=False)
        pdf = Pdf.objects.get(invoice_account=self.account)
        self.assertEqual(pdf.task_id, "task-1")
        self.assertEqual(render.delay.call_args.args, (template.id, pdf.id))
        self.assertEqual(
            render.delay.call_args.kwargs["context"]["receiver_address"],
            "IYPT\n1 Main Street",
        )

    def test_missing_invoice_template_is_explained(self):
        with mock.patch("apps.account.views.render_to_pdf") as render:
            response = self.client.get(self.url, follow=True)
        self.assertRedirects(response, self.account_page)
        self.assertContains(response, "no invoice template yet")
        render.delay.assert_not_called()
        self.assertFalse(Pdf.objects.exists())
