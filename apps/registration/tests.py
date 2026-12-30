from datetime import timedelta

from django.contrib.auth.models import Permission, User
from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django_downloadview import temporary_media_root

from apps.account.models import ActiveUser, Attendee, ParticipationRole
from apps.jury.models import PossibleJuror
from apps.registration.models import (
    Application,
    AttendeeProperty,
    AttendeePropertyValue,
    UserProperty,
    UserPropertyValue,
)
from apps.registration.validators import role_open
from apps.team.models import Team, TeamMember, TeamRole
from apps.tournament.models import Origin, Tournament


class DownloadTests(TestCase):
    def setUp(self):
        self.tournament = Tournament.objects.create(name="Cup", slug="cup")
        self.profile = ActiveUser.objects.create(
            user=User.objects.create(username="anna")
        )

    def test_missing_files_return_404(self):
        self.assertEqual(self.client.get("/registration/cup/logo/").status_code, 404)
        self.client.force_login(self.profile.user)
        for url in (
            reverse("account:avatar"),
            "/registration/data/file/a/1/1/document.pdf",
            f"/registration/data/file/u/{self.profile.pk}/1/document.pdf",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def assert_download_then_missing(self, url, field, name):
        field.save(name, ContentFile(b"content"))
        self.assertEqual(b"".join(self.client.get(url).streaming_content), b"content")
        field.storage.delete(field.name)
        self.assertEqual(self.client.get(url).status_code, 404)

    @temporary_media_root()
    def test_downloads_with_missing_storage_files(self):
        self.assert_download_then_missing(
            reverse("registration:tournament_logo", args=[self.tournament.slug]),
            self.tournament.logo,
            "logo.png",
        )
        self.client.force_login(self.profile.user)
        self.assert_download_then_missing(
            reverse("account:avatar"), self.profile.avatar, "avatar.png"
        )
        value = UserPropertyValue.objects.create(
            author=self.profile,
            user=self.profile,
            property=UserProperty.objects.create(
                name="Document", type=UserProperty.PDF
            ),
        )
        url = reverse(
            "registration:file_property",
            args=["u", self.profile.pk, value.pk, "document.pdf"],
        )
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assert_download_then_missing(url, value.file_value, "document.pdf")

    def join_team(self, attendee, manager=False):
        origin = Origin.objects.create(
            tournament=self.tournament, name="Test", slug="test"
        )
        return TeamMember.objects.create(
            team=Team.objects.create(tournament=self.tournament, origin=origin),
            role=TeamRole.objects.create(tournament=self.tournament, name="Member"),
            attendee=attendee,
            manager=manager,
        )

    @temporary_media_root()
    def test_attendee_file_requires_owner_or_manager_in_same_tournament(self):
        self.client.force_login(self.profile.user)
        attendee = Attendee.objects.create(
            active_user=self.profile, tournament=self.tournament
        )
        value = AttendeePropertyValue.objects.create(
            author=self.profile,
            attendee=attendee,
            property=AttendeeProperty.objects.create(
                tournament=self.tournament, name="Document", type=AttendeeProperty.PDF
            ),
            file_value=ContentFile(b"document", name="document.pdf"),
        )
        url = reverse(
            "registration:file_property",
            args=["a", attendee.pk, value.pk, "document.pdf"],
        )
        self.profile.active = attendee
        self.profile.save()
        self.assertEqual(b"".join(self.client.get(url).streaming_content), b"document")
        reader = ActiveUser.objects.create(user=User.objects.create(username="reader"))
        reader.active = Attendee.objects.create(
            active_user=reader, tournament=self.tournament
        )
        reader.save()
        self.client.force_login(reader.user)
        member = self.join_team(reader.active)
        TeamMember.objects.create(team=member.team, role=member.role, attendee=attendee)
        self.assertEqual(self.client.get(url).status_code, 404)
        member.manager = True
        member.save()
        self.assertEqual(b"".join(self.client.get(url).streaming_content), b"document")

        self.client.force_login(self.profile.user)
        self.profile.active = Attendee.objects.create(
            active_user=self.profile,
            tournament=Tournament.objects.create(name="Other", slug="other"),
        )
        self.profile.save()
        self.profile.user.is_superuser = True
        self.profile.user.save()
        self.assertEqual(self.client.get(url).status_code, 404)

    @temporary_media_root()
    def test_application_download_requires_permission_and_requested_document(self):
        self.profile.active = Attendee.objects.create(
            active_user=self.profile, tournament=self.tournament
        )
        self.profile.save()
        self.client.force_login(self.profile.user)
        team = self.join_team(self.profile.active, manager=True).team
        owner = ActiveUser.objects.create(
            user=User.objects.create(username="applicant")
        )
        prop = UserProperty.objects.create(name="Document", type=UserProperty.PDF)
        document = AttendeeProperty.objects.create(
            tournament=self.tournament,
            name="Document",
            type=AttendeeProperty.PDF,
            user_property=prop,
        )
        value = UserPropertyValue.objects.create(
            author=owner,
            user=owner,
            property=prop,
            file_value=ContentFile(b"document", name="document.pdf"),
        )
        url = reverse(
            "registration:file_property", args=["u", owner.pk, value.pk, "document.pdf"]
        )

        for permission, role_type, fields in (
            ("accept_juror", ParticipationRole.JUROR, None),
            ("accept_role", ParticipationRole.VISITOR, {}),
            ("accept_team", ParticipationRole.TEAM_MANAGER, {"origin": team.origin}),
            ("manage_team", ParticipationRole.STUDENT, {"team": team}),
        ):
            with self.subTest(permission=permission):
                role = ParticipationRole.objects.create(
                    tournament=self.tournament, name=role_type, type=role_type
                )
                if fields is None:
                    PossibleJuror.objects.create(
                        person=owner, tournament=self.tournament
                    )
                else:
                    Application.objects.create(
                        applicant=owner,
                        tournament=self.tournament,
                        participation_role=role,
                        **fields,
                    )
                document.apply_required.add(role)
                self.profile.user.user_permissions.clear()
                self.assertEqual(self.client.get(url).status_code, 404)
                self.profile.user.user_permissions.add(
                    Permission.objects.get(
                        content_type__app_label="registration", codename=permission
                    )
                )
                self.assertEqual(
                    b"".join(self.client.get(url).streaming_content), b"document"
                )
                document.apply_required.clear()
                self.assertEqual(self.client.get(url).status_code, 404)


class RoleOpenTests(TestCase):

    def setUp(self):
        self.trn = Tournament.objects.create(name="Test Cup", slug="test-cup")

    def role(self, roletype, deadline):
        return ParticipationRole.objects.create(
            tournament=self.trn,
            name=roletype,
            type=roletype,
            application_deadline=deadline,
        )

    def test_role_without_deadline_is_open(self):
        self.role(ParticipationRole.TEAM_MANAGER, None)
        self.assertTrue(role_open(self.trn, ParticipationRole.TEAM_MANAGER))

    def test_future_deadline_is_open(self):
        self.role(ParticipationRole.TEAM_MANAGER, timezone.now() + timedelta(days=1))
        self.assertTrue(role_open(self.trn, ParticipationRole.TEAM_MANAGER))

    def test_past_deadline_is_closed(self):
        self.role(ParticipationRole.IOC, timezone.now() - timedelta(days=1))
        self.assertFalse(role_open(self.trn, ParticipationRole.IOC))

    def test_missing_role_is_closed(self):
        self.assertFalse(role_open(self.trn, ParticipationRole.VISITOR))

    def test_several_types_open_if_any_is_open(self):
        self.role(ParticipationRole.STUDENT, timezone.now() - timedelta(days=1))
        self.role(ParticipationRole.JUROR, None)
        self.assertTrue(
            role_open(self.trn, ParticipationRole.STUDENT, ParticipationRole.JUROR)
        )

    def test_other_tournament_does_not_open_a_role(self):
        other = Tournament.objects.create(name="Other Cup", slug="other-cup")
        ParticipationRole.objects.create(
            tournament=other, name="Team Manager", type=ParticipationRole.TEAM_MANAGER
        )
        self.assertFalse(role_open(self.trn, ParticipationRole.TEAM_MANAGER))


class ApplyPossibleJurorPageTests(TestCase):

    def page(self, ask_experience):
        trn = Tournament.objects.create(
            name="Test Cup",
            slug="test-cup-%s" % ask_experience,
            registration_open=timezone.now() - timedelta(days=1),
            registration_close=timezone.now() + timedelta(days=1),
            possiblejuror_ask_experience=ask_experience,
        )
        user = User.objects.create(username="anna-%s" % ask_experience)
        ActiveUser.objects.create(user=user)
        self.client.force_login(user)
        return self.client.get(
            reverse("registration:apply_possiblejuror", args=[trn.slug])
        )

    def test_page_names_the_tournament(self):
        self.assertContains(self.page(True), "Apply for Test Cup as Possible Juror")

    def test_experience_text_only_when_asked(self):
        self.assertContains(self.page(True), "Please rate your experience")
        self.assertNotContains(self.page(False), "Please rate your experience")
