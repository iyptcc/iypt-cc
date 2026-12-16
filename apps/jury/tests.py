from django.contrib.auth.models import Group, Permission, User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.account.models import ActiveUser, Attendee
from apps.jury.models import Juror, JurorRole, JurorSession, PossibleJuror
from apps.jury.preview import import_plan
from apps.plan.models import Fight, Room, Round
from apps.tournament.models import Tournament

NEW, LOW, HIGH = Juror.EXPERIENCE_NEW, Juror.EXPERIENCE_LOW, Juror.EXPERIENCE_HIGH


class ImportPlanTests(TestCase):

    def setUp(self):
        self.old = Tournament.objects.create(name="Old Cup", slug="old-cup")
        self.new = Tournament.objects.create(name="New Cup", slug="new-cup")
        room = Room.objects.create(
            tournament=self.old, name="A", location="A", slug="a"
        )
        self.fight = Fight.objects.create(
            room=room, round=Round.objects.create(order=1, tournament=self.old)
        )
        self.roles = {
            t: JurorRole.objects.create(tournament=self.old, type=t, name=t)
            for t in (JurorRole.CHAIR, JurorRole.JUROR, JurorRole.NONVOTING)
        }
        self.order = 0

    def pool(self, name, experience, approved=True, sat_as=()):
        person = ActiveUser.objects.create(user=User.objects.create(username=name))
        PossibleJuror.objects.create(
            person=person,
            tournament=self.old,
            experience=experience,
            approved_at=timezone.now() if approved else None,
        )
        if sat_as:
            juror = Juror.objects.create(
                attendee=Attendee.objects.create(
                    active_user=person, tournament=self.old
                )
            )
            for role in sat_as:
                self.order += 1
                JurorSession.objects.create(
                    juror=juror,
                    fight=self.fight,
                    role=self.roles[role],
                    order=self.order,
                )
        return person

    def plan(self):
        return {
            pj.person.user.username: (pending is not None, level)
            for pj, pending, level in import_plan(self.old, self.new)
        }

    def test_levels_are_raised_never_lowered(self):
        self.pool("idle", NEW)
        self.pool("juror", NEW, sat_as=[JurorRole.JUROR])
        self.pool("chair", LOW, sat_as=[JurorRole.JUROR, JurorRole.CHAIR])
        self.pool("high_juror", HIGH, sat_as=[JurorRole.JUROR])
        self.pool("nonvoting", NEW, sat_as=[JurorRole.NONVOTING])
        self.assertEqual(
            self.plan(),
            {
                "idle": (False, NEW),
                "juror": (False, LOW),
                "chair": (False, HIGH),
                "high_juror": (False, HIGH),
                "nonvoting": (False, NEW),
            },
        )

    def test_never_approved_pool_entries_are_left_out(self):
        self.pool("unapproved", LOW, approved=False, sat_as=[JurorRole.JUROR])
        self.assertEqual(self.plan(), {})

    def test_pending_applications_take_the_pool_data(self):
        chair = self.pool("chair", LOW, sat_as=[JurorRole.CHAIR])
        nonvoting = self.pool("nonvoting", LOW, sat_as=[JurorRole.NONVOTING])
        accepted = self.pool("accepted", LOW, sat_as=[JurorRole.CHAIR])
        newcomer = ActiveUser.objects.create(
            user=User.objects.create(username="newcomer")
        )
        for person in (chair, nonvoting, newcomer):
            PossibleJuror.objects.create(person=person, tournament=self.new)
        PossibleJuror.objects.create(
            person=accepted, tournament=self.new, approved_at=timezone.now()
        )
        # nonvoting-only and already accepted stay as they are, newcomer is not in the pool
        self.assertEqual(self.plan(), {"chair": (True, HIGH)})


class ImportViewTests(ImportPlanTests):

    def login(self, superuser):
        user = User.objects.create(username="jc", is_superuser=superuser)
        profile = ActiveUser.objects.create(user=user)
        # jury app access only, without the right to accept jurors
        jury = Group.objects.create(name="Jury")
        jury.permissions.add(Permission.objects.get(codename="app_jury"))
        user.groups.add(jury)
        for trn in (self.old, self.new):
            att = Attendee.objects.create(active_user=profile, tournament=trn)
            att.groups.add(jury)
        profile.active = att
        profile.save()
        self.client.force_login(user)

    def post_import(self, tournament):
        return self.client.post(
            reverse("jury:possiblejurors"),
            {"stage": "1", "_import": "1", "tournament": tournament},
        )

    def test_import_without_tournament_shows_an_error(self):
        self.login(superuser=True)
        response = self.post_import("")
        self.assertContains(response, "Choose the tournament to import from.")
        # the error sits in the actions box, which must stay open to show it
        self.assertNotContains(response, "collapsed-box")

    def test_preview_marks_approved_applications(self):
        self.login(superuser=True)
        chair = self.pool("chair", LOW, sat_as=[JurorRole.CHAIR])
        PossibleJuror.objects.create(person=chair, tournament=self.new)
        response = self.post_import(self.old.id)
        self.assertContains(response, "pending application, will be approved")
        self.assertContains(response, "Import from tournament (1)")

    def test_import_needs_the_accept_juror_permission(self):
        self.login(superuser=False)
        self.assertEqual(self.post_import(self.old.id).status_code, 403)

    def confirm_import(self, preview, plan=None):
        ctx = preview.context
        return self.client.post(
            reverse("jury:possiblejurors"),
            {
                ctx["stage_field"]: "2",
                ctx["hash_field"]: ctx["hash_value"],
                "action": "_import",
                "tournament": self.old.id,
                "plan": ctx["plan"] if plan is None else plan,
            },
        )

    def test_confirmed_import_writes_the_plan(self):
        self.login(superuser=True)
        chair = self.pool("chair", LOW, sat_as=[JurorRole.CHAIR])
        self.pool("idle", NEW)
        pending = PossibleJuror.objects.create(person=chair, tournament=self.new)
        self.confirm_import(self.post_import(self.old.id))
        rows = {
            pj.person.user.username: pj
            for pj in PossibleJuror.objects.filter(tournament=self.new)
        }
        self.assertEqual(rows["chair"].pk, pending.pk)
        self.assertEqual(rows["chair"].experience, HIGH)
        self.assertEqual(rows["idle"].experience, NEW)
        self.assertTrue(all(pj.approved_at for pj in rows.values()))

    def test_switching_tournament_after_preview_imports_nothing(self):
        self.login(superuser=True)
        self.pool("idle", NEW)
        preview = self.post_import(self.old.id)
        other = Tournament.objects.create(name="Other Cup", slug="other-cup")
        profile = ActiveUser.objects.get(user__username="jc")
        profile.active = Attendee.objects.create(active_user=profile, tournament=other)
        profile.save()
        self.confirm_import(preview)
        self.assertFalse(
            PossibleJuror.objects.filter(tournament__in=[self.new, other]).exists()
        )

    def test_decision_made_after_preview_is_kept(self):
        self.login(superuser=True)
        chair = self.pool("chair", LOW, sat_as=[JurorRole.CHAIR])
        pending = PossibleJuror.objects.create(person=chair, tournament=self.new)
        preview = self.post_import(self.old.id)
        pending.experience, pending.approved_at = NEW, timezone.now()
        pending.save()
        self.confirm_import(preview)
        pending.refresh_from_db()
        self.assertEqual(pending.experience, NEW)

    def test_entry_approved_after_preview_is_not_imported(self):
        self.login(superuser=True)
        late = self.pool("late", LOW, approved=False)
        preview = self.post_import(self.old.id)
        PossibleJuror.objects.filter(person=late, tournament=self.old).update(
            approved_at=timezone.now()
        )
        self.confirm_import(preview)
        self.assertFalse(
            PossibleJuror.objects.filter(tournament=self.new, person=late).exists()
        )

    def test_confirmation_without_a_valid_preview_imports_nothing(self):
        self.login(superuser=True)
        self.pool("idle", NEW)
        preview = self.post_import(self.old.id)
        for plan in ("", "forged"):
            self.confirm_import(preview, plan=plan)
        self.assertFalse(PossibleJuror.objects.filter(tournament=self.new).exists())
