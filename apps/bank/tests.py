from datetime import timedelta

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.account.models import ActiveUser, Attendee, ParticipationRole
from apps.bank.models import Account, Payment
from apps.bank.utils import expected_fees, invoiced_payment, request_fees
from apps.team.models import Team, TeamMember, TeamRole
from apps.tournament.models import Origin, Tournament


class FeeInvoicingTests(TestCase):
    """A team with a team fee of 1500 and a visitor fee of 350."""

    def setUp(self):
        self.trn = Tournament.objects.create(
            name="Test Cup",
            slug="test-cup",
            fee_team=1500,
            bank_default_due=timezone.now() + timedelta(days=30),
        )
        origin = Origin.objects.create(name="Austria", tournament=self.trn)
        self.team = Team.objects.create(tournament=self.trn, origin=origin)
        leader = TeamRole.objects.create(
            tournament=self.trn, name="Leader", type=TeamRole.LEADER
        )
        associated = TeamRole.objects.create(
            tournament=self.trn, name="Associated", type=TeamRole.ASSOCIATED
        )
        visitor_role = ParticipationRole.objects.create(
            tournament=self.trn,
            name="Visitor",
            type=ParticipationRole.VISITOR,
            fee=350,
        )

        self.manager = self.person("tina", "Tina", "Manager")
        TeamMember.objects.create(
            attendee=self.manager, team=self.team, role=leader, manager=True
        )
        self.visitor = self.person("vera", "Vera", "Visitor")
        self.visitor.roles.add(visitor_role)
        TeamMember.objects.create(
            attendee=self.visitor, team=self.team, role=associated
        )
        self.organiser = self.person("otto", "Otto", "Organiser")
        self.organiser.active_user.user.user_permissions.add(
            Permission.objects.get(codename="app_bank")
        )

        self.organisers = Account.objects.create(name="Organisers")
        self.organisers.owners.add(self.organiser)
        self.trn.bank_default_account = self.organisers
        self.trn.save()
        self.account = Account.objects.create(team=self.team, name="Team Austria")
        self.account.owners.add(self.manager)

        self.fees = expected_fees(self.team)
        self.team_fee = "fee_team_0_0_0"
        self.visitor_fee = "fee_role_%d_%d_0" % (self.visitor.id, visitor_role.id)
        self.pay_page = reverse("registration:team_payment", args=[origin.slug])
        self.bill_page = reverse("bank:payment_team_request", args=[self.team.id])

    def person(self, username, first_name, last_name):
        user = User.objects.create(
            username=username, first_name=first_name, last_name=last_name
        )
        profile = ActiveUser.objects.create(user=user)
        attendee = Attendee.objects.create(active_user=profile, tournament=self.trn)
        profile.active = attendee
        profile.save()
        return attendee

    def login(self, attendee):
        self.client.force_login(attendee.active_user.user)

    def total(self):
        return sum(p.amount for p in Payment.objects.all())

    def pay(self, **extra):
        """Go through both steps of the team manager's page with every fee ticked.

        Returns what the last step sends, so that a test can send it again.
        """
        data = {
            "account": self.account.id,
            "new_account": "",
            self.team_fee: "on",
            self.visitor_fee: "on",
            **extra,
        }
        preview = self.client.post(self.pay_page, {**data, "stage": "1"})
        self.assertEqual(preview.status_code, 200)
        last_step = {**data, "stage": "2", "hash": preview.context["hash_value"]}
        done = self.client.post(self.pay_page, last_step)
        self.assertRedirects(
            done, reverse("account:accounts"), fetch_redirect_response=False
        )
        return last_step

    # the fees themselves

    def test_expected_fees(self):
        self.assertEqual(
            [(fee["type"], fee["amount"]) for fee in self.fees],
            [(Payment.TEAM, 1500), (Payment.ROLE, 350)],
        )

    def test_request_fees_leaves_out_what_is_invoiced(self):
        created, skipped = request_fees(
            self.team, self.fees[:1], self.account, self.organisers, self.manager
        )
        self.assertEqual((len(created), skipped), (1, []))
        self.assertEqual(created[0].ref_team, self.team)

        created, skipped = request_fees(
            self.team, self.fees, self.account, self.organisers, self.manager
        )
        self.assertEqual([p.ref_attendee for p in created], [self.visitor])
        self.assertEqual(skipped, self.fees[:1])
        self.assertEqual(self.total(), 1850)

    def test_aborted_request_frees_the_fee(self):
        created, _ = request_fees(
            self.team, self.fees, self.account, self.organisers, self.manager
        )
        team_payment = created[0]
        self.assertEqual(invoiced_payment(self.fees[0], self.team), team_payment)

        team_payment.aborted_at = timezone.now()
        team_payment.save()
        self.assertIsNone(invoiced_payment(self.fees[0], self.team))
        self.assertIsNotNone(invoiced_payment(self.fees[1], self.team))

    def test_invoice_on_another_account_counts(self):
        own_account = Account.objects.create(name="Vera")
        own_account.owners.add(self.visitor)
        request_fees(
            self.team, self.fees[1:], own_account, self.organisers, self.visitor
        )

        self.login(self.manager)
        page = self.client.get(self.pay_page)
        self.assertTrue(page.context["form"].fields[self.visitor_fee].disabled)
        self.assertFalse(page.context["form"].fields[self.team_fee].disabled)
        self.assertContains(page, "already invoiced to another account")
        self.pay()
        self.assertEqual(self.total(), 1850)

    # the team manager's page

    def test_team_manager_invoices_each_fee_once(self):
        self.login(self.manager)
        self.pay()
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)
        self.assertEqual(
            set(Payment.objects.values_list("sender", "receiver")),
            {(self.account.id, self.organisers.id)},
        )

    def test_sending_the_last_step_again_adds_nothing(self):
        self.login(self.manager)
        last_step = self.pay()
        for _ in range(3):
            self.client.post(self.pay_page, last_step)
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)

    def test_opening_the_page_again_adds_nothing(self):
        self.login(self.manager)
        self.pay()

        page = self.client.get(self.pay_page)
        self.assertContains(page, "already invoiced to account %d" % self.account.id)
        for name in (self.team_fee, self.visitor_fee):
            self.assertTrue(page.context["form"].fields[name].disabled)

        # ticking the locked boxes anyway
        self.pay()
        self.pay(account="", new_account="Second account")
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)
        self.assertFalse(Account.objects.filter(name="Second account").exists())

    def test_fees_can_be_invoiced_one_after_the_other(self):
        self.login(self.manager)
        self.pay(**{self.visitor_fee: ""})
        self.assertEqual(self.total(), 1500)
        self.pay()
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)

    # the organisers' billing form

    def bill(self):
        return self.client.post(
            self.bill_page,
            {
                "sender": self.account.id,
                "receiver": self.organisers.id,
                self.team_fee: "on",
                self.visitor_fee: "on",
            },
            follow=True,
        )

    def test_organiser_bills_each_fee_once(self):
        self.login(self.organiser)
        page = self.bill()
        self.assertRedirects(page, self.bill_page)
        self.assertContains(page, "Invoiced Team fee for Austria")
        self.assertContains(page, "already invoiced to account %d" % self.account.id)
        self.assertEqual(self.total(), 1850)

        self.bill()
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)

    def test_organiser_cannot_bill_what_the_team_manager_invoiced(self):
        self.login(self.manager)
        self.pay()
        self.login(self.organiser)
        self.bill()
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(self.total(), 1850)
