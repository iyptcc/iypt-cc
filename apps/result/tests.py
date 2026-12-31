import json
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import patch, MagicMock

from django.contrib.auth.models import AnonymousUser
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from apps.plan.models import Event
from apps.result.rounding import ScoreDisplay, round_half_up
from apps.result.templatetags.rounding import halfup
from apps.result.utils import _fightresult, _ranking
from apps.tournament.models import Origin, Tournament


def make_round(publish_ranking, fights, unrounded_tsp=False):
    """Mock Round object exposing round.publish_ranking and round.fight_set.all()."""
    round_obj = MagicMock()
    round_obj.publish_ranking = publish_ranking
    round_obj.fight_set.all.return_value = fights
    round_obj.tournament.ranking_unrounded_tsp = unrounded_tsp
    return round_obj


class RankingTiesTests(SimpleTestCase):

    @patch("apps.result.utils._fightresult")
    def test_ranking_matches_expected_grades(self, mock_fightresult):
        fight = MagicMock()
        round1 = make_round(True, [fight])

        mock_fightresult.return_value = {
            'room': 'A',
            'round': 1,
            'result': [{'pk': 25, 'won': True, 'name': 'Austria', 'sp': Decimal('19.9'), 'slug': 'austria'},
                       {'pk': 4, 'won': False, 'name': 'Bahrain', 'sp': Decimal('12.8'), 'slug': 'bahrain'},
                       {'pk': 21, 'won': False, 'name': 'Albania', 'sp': Decimal('0.0'), 'slug': 'albania'}
                    ]
        }

        grades = _ranking([round1], use_cache=False)

        expected = [
            [
                {
                    "rank": 1,
                    "pk": 25,
                    "team": "Austria",
                    "slug": "austria",
                    "tsp": Decimal("19.9"),
                    "won": 1,
                    "sp": [(Decimal("19.9"), True, "A")],
                    "all_won": True,
                },
                {
                    "rank": 2,
                    "pk": 4,
                    "team": "Bahrain",
                    "slug": "bahrain",
                    "tsp": Decimal("12.8"),
                    "won": 0,
                    "sp": [(Decimal("12.8"), False, "A")],
                    "all_won": False,
                },
                {
                    "rank": 3,
                    "pk": 21,
                    "team": "Albania",
                    "slug": "albania",
                    "tsp": Decimal("0.0"),
                    "won": 0,
                    "sp": [(Decimal("0.0"), False, "A")],
                    "all_won": False,
                },
            ]
        ]

        self.assertEqual(grades, expected)

    @patch("apps.result.utils._fightresult")
    def test_same_tsp_different_won_breaks_tie_by_won(self, mock_fightresult):
        fight_r1 = MagicMock()
        fight_r2 = MagicMock()

        round1 = make_round(True, [fight_r1])
        round2 = make_round(True, [fight_r2])

        def side_effect(fight, use_cache=True):
            if fight is fight_r1:
                # Both teams win round 1 with equal sp -> tied rank 1
                return {
                    "room": "A",
                    "round": 1,
                    "result": [
                        {"pk": 25, "won": True, "name": "Austria", "sp": Decimal("15.0"), "slug": "austria"},
                        {"pk": 4, "won": True, "name": "Bahrain", "sp": Decimal("15.0"), "slug": "bahrain"},
                    ],
                }
            # Round 2: Bahrain wins again, Austria loses. tsp ends up equal.
            return {
                "room": "A",
                "round": 2,
                "result": [
                    {"pk": 25, "won": False, "name": "Austria", "sp": Decimal("5.0"), "slug": "austria"},
                    {"pk": 4, "won": True, "name": "Bahrain", "sp": Decimal("5.0"), "slug": "bahrain"},
                ],
            }

        mock_fightresult.side_effect = side_effect

        grades = _ranking([round1, round2], use_cache=False)

        #print("grades", json.dumps(grades, indent=2, default=str))
        final = {t["pk"]: t for t in grades[-1]}

        # Same total tsp for both teams
        self.assertEqual(final[25]["tsp"], Decimal("20.0"))
        self.assertEqual(final[4]["tsp"], Decimal("20.0"))

        # But different won counts
        self.assertEqual(final[25]["won"], 1)  # won round 1 only
        self.assertEqual(final[4]["won"], 2)  # won both rounds

        # Bahrain (more wins) ranks above Austria despite equal tsp
        self.assertEqual(final[4]["rank"], 1)
        self.assertEqual(final[25]["rank"], 2)

        # all_won reflects perfect record only
        self.assertFalse(final[25]["all_won"])  # lost round 2
        self.assertTrue(final[4]["all_won"])  # won every fight

        # rank_diff: both tied rank 1 after round 1.
        # Bahrain stays at rank 1 -> diff = 1 - 1 = 0
        self.assertEqual(final[4]["rank_diff"], 0)
        # Austria drops from rank 1 to rank 2 -> diff = 1 - 2 = -1
        self.assertEqual(final[25]["rank_diff"], -1)


class RankingTspAccumulationTests(SimpleTestCase):
    """Legacy tsp sums the (rounded) fight SPs; in full-precision mode the
    fight results already carry unrounded SPs, so the tsp is their exact sum
    and is only rounded for display by the result.rounding filters."""

    def _rank(self, sps_r1, sps_r2, unrounded_tsp):
        fight_r1 = MagicMock()
        fight_r2 = MagicMock()

        round1 = make_round(True, [fight_r1], unrounded_tsp)
        round2 = make_round(True, [fight_r2], unrounded_tsp)

        def side_effect(fight, use_cache=True):
            sps = sps_r1 if fight is fight_r1 else sps_r2
            return {
                "room": "A",
                "round": 1 if fight is fight_r1 else 2,
                "result": [
                    {"pk": 25, "won": True, "name": "Austria",
                     "sp": sps[0], "slug": "austria"},
                    {"pk": 4, "won": False, "name": "Bahrain",
                     "sp": sps[1], "slug": "bahrain"},
                ],
            }

        with patch("apps.result.utils._fightresult", side_effect=side_effect):
            grades = _ranking([round1, round2], use_cache=False)
        return {t["pk"]: t for t in grades[-1]}

    def test_legacy_tsp_sums_rounded_sps(self):
        final = self._rank(
            [Decimal("19.3"), Decimal("10.0")],
            [Decimal("20.3"), Decimal("10.0")],
            unrounded_tsp=False,
        )
        self.assertEqual(final[25]["tsp"], Decimal("39.6"))
        self.assertEqual(final[4]["tsp"], Decimal("20.0"))
        # legacy totals are exported as summed, no cut applied
        self.assertEqual(str(final[25]["tsp"]), "39.6")

    def test_full_precision_tsp_is_exact_sum(self):
        final = self._rank(
            [Decimal("19.25"), Decimal("10.0")],
            [Decimal("20.25"), Decimal("10.0")],
            unrounded_tsp=True,
        )
        # exact, never rounded in the calculation
        self.assertEqual(final[25]["tsp"], Decimal("39.50"))
        self.assertEqual(final[4]["tsp"], Decimal("20.0"))


def make_attendance(pk, name, grade_average):
    attendance = MagicMock()
    attendance.team.pk = pk
    attendance.team_id = pk
    attendance.team.origin.name = name
    attendance.team.origin.slug = name.lower()
    attendance.grade_average = grade_average
    return attendance


class FightSpRoundingTests(SimpleTestCase):
    """Legacy fight SPs bake in half-up rounding; in full-precision mode the
    SP stays exact and is rounded only for display. (Official IYPT pages round
    halves up in every consistently-generated cell and in all totals; their
    winner cells on exact halves are a known inconsistency of the iypt.ch
    generator that no rounding rule reproduces.)"""

    def _fightresult(self, unrounded_tsp):
        fight = MagicMock()
        fight.pk = 1
        fight.round.review_phase = False
        fight.round.tournament.ranking_unrounded_tsp = unrounded_tsp
        fight.round.order = 1
        fight.room.name = "A"

        stage = MagicMock()
        # 6.75 * factor 3 = 20.25, exactly on the rounding boundary
        stage.rep_attendance_grades = make_attendance(25, "Austria", Decimal("6.75"))
        stage.opp_attendance_grades = make_attendance(4, "Bahrain", Decimal("5"))
        fight.stage_set.all.return_value = [stage]

        with patch("apps.result.utils._report_factor", return_value=3.0), patch(
            "apps.result.utils._opposition_factor", return_value=2.0
        ), patch("apps.result.utils._att_penalty", return_value=0):
            context = _fightresult(fight, use_cache=False)
        return {t["pk"]: t for t in context["result"]}

    def test_legacy_sp_rounds_half_up(self):
        result = self._fightresult(unrounded_tsp=False)
        self.assertEqual(result[25]["sp"], Decimal("20.3"))
        self.assertEqual(result[4]["sp"], Decimal("10.0"))

    def test_full_precision_sp_stays_exact(self):
        result = self._fightresult(unrounded_tsp=True)
        self.assertEqual(result[25]["sp"], Decimal("20.25"))
        self.assertEqual(str(result[25]["sp"]), "20.25")
        self.assertEqual(result[4]["sp"], Decimal("10.0"))


class FullPrecisionTieTests(SimpleTestCase):
    """With 7 jurors the stage average divides by 6 and Decimal keeps 28
    noisy digits, so two exactly tied SPs computed from different grades
    must still compare equal: both teams win the fight."""

    def test_tied_sps_with_seven_jurors_both_win(self):
        fight = MagicMock()
        fight.pk = 1
        fight.round.review_phase = True
        fight.round.tournament.ranking_unrounded_tsp = True
        fight.round.order = 1
        fight.room.name = "A"

        def att(pk, name, total):
            # StageAttendance.average(): five middle grades plus the mean of
            # the two extremes, divided by 6
            return make_attendance(pk, name, Decimal(total) / 6)

        # A: 44/6*3 + 38/6*1 + 42/6*2 = B: 32/6*2 + 47.5/6*3 + 47.5/6*1 = 254/6
        stages = []
        for rep, opp, rev in [
            (att(1, "A", "44"), att(2, "B", "32"), att(3, "C", "30")),
            (att(2, "B", "47.5"), att(3, "C", "30"), att(1, "A", "38")),
            (att(3, "C", "30"), att(1, "A", "42"), att(2, "B", "47.5")),
        ]:
            stage = MagicMock()
            stage.rep_attendance_grades = rep
            stage.opp_attendance_grades = opp
            stage.rev_attendance_grades = rev
            stages.append(stage)
        fight.stage_set.all.return_value = stages

        with patch("apps.result.utils._report_factor", return_value=3.0), patch(
            "apps.result.utils._opposition_factor", return_value=2.0
        ), patch("apps.result.utils._review_factor", return_value=1.0), patch(
            "apps.result.utils._att_penalty", return_value=0
        ):
            result = {t["pk"]: t for t in _fightresult(fight, use_cache=False)["result"]}

        self.assertEqual(result[1]["sp"], result[2]["sp"])
        self.assertTrue(result[1]["won"])
        self.assertTrue(result[2]["won"])
        self.assertFalse(result[3]["won"])

    @patch("apps.result.utils._fightresult")
    def test_tied_tsp_from_different_sps_shares_rank(self, mock_fightresult):
        """Nine-decimal SPs keep a residue that depends on the grades, so the
        same true total (374/6, one win each) can differ in the ninth decimal."""
        fight_r1, fight_r2 = MagicMock(), MagicMock()
        round1 = make_round(True, [fight_r1], unrounded_tsp=True)
        round2 = make_round(True, [fight_r2], unrounded_tsp=True)

        def side_effect(fight, use_cache=True):
            if fight is fight_r1:  # A 254/6, B 124/6
                return {"room": "A", "round": 1, "result": [
                    {"pk": 1, "won": True, "name": "A", "sp": Decimal("42.333333333"), "slug": "a"},
                    {"pk": 2, "won": False, "name": "B", "sp": Decimal("20.666666667"), "slug": "b"},
                ]}
            return {"room": "A", "round": 2, "result": [  # B 250/6, A 120/6
                {"pk": 2, "won": True, "name": "B", "sp": Decimal("41.666666667"), "slug": "b"},
                {"pk": 1, "won": False, "name": "A", "sp": Decimal("20"), "slug": "a"},
            ]}

        mock_fightresult.side_effect = side_effect
        final = {t["pk"]: t for t in _ranking([round1, round2], use_cache=False)[-1]}

        self.assertEqual(final[1]["rank"], 1)
        self.assertEqual(final[2]["rank"], 1)
        # exported totals agree with the shared rank
        self.assertEqual(str(final[1]["tsp"]), "62.333333")
        self.assertEqual(str(final[2]["tsp"]), "62.333333")


class DisplayRoundingTests(SimpleTestCase):
    """Score displays round halves up via result.rounding, an explicit rule
    independent of Django's floatformat (whose rounding has changed across
    Django releases) and of locale formatting."""

    def test_sp_display_rounds_half_up(self):
        self.assertEqual(round_half_up(Decimal("20.25"), 1), Decimal("20.3"))
        self.assertEqual(round_half_up(Decimal("46.25"), 1), Decimal("46.3"))

    def test_weighted_average_display_rounds_half_up(self):
        self.assertEqual(round_half_up(Decimal("11.625"), 2), Decimal("11.63"))

    def test_non_halves_unchanged(self):
        self.assertEqual(round_half_up(Decimal("20.24"), 1), Decimal("20.2"))
        self.assertEqual(round_half_up(Decimal("20.26"), 1), Decimal("20.3"))

    def test_none_renders_empty(self):
        self.assertEqual(round_half_up(None, 1), "")

    def test_template_filter(self):
        self.assertEqual(halfup(Decimal("20.25"), 1), Decimal("20.3"))


class ScoreDisplayTests(SimpleTestCase):
    """Displayed decimals follow the tournament's ranking arithmetic."""

    def test_full_precision_shows_three_decimals(self):
        display = ScoreDisplay(tournament=MagicMock(ranking_unrounded_tsp=True))
        self.assertEqual((display.score, display.average), (3, 3))

    def test_legacy_shows_one_and_two_decimals(self):
        display = ScoreDisplay(tournament=MagicMock(ranking_unrounded_tsp=False))
        self.assertEqual((display.score, display.average), (1, 2))

    def test_without_tournament_falls_back_to_legacy(self):
        self.assertEqual(ScoreDisplay().places, ScoreDisplay.LEGACY)

    def test_logged_in_user_without_slug_uses_active_tournament(self):
        request = MagicMock(resolver_match=None)
        request.user.is_authenticated = True
        request.user.profile.tournament.ranking_unrounded_tsp = True
        self.assertEqual(ScoreDisplay(request=request).score, 3)

    def test_anonymous_without_slug_is_legacy(self):
        request = MagicMock(resolver_match=None)
        request.user.is_authenticated = False
        self.assertEqual(ScoreDisplay(request=request).score, 1)

    def test_template_prints_exact_value_with_three_places(self):
        template = Template("{% load rounding %}{{ v|halfup:score_display.score }}")
        display = ScoreDisplay(tournament=MagicMock(ranking_unrounded_tsp=True))
        out = template.render(
            Context({"v": Decimal("225.375"), "score_display": display})
        )
        self.assertEqual(out, "225.375")


class ScoreDisplaySlugTests(TestCase):
    """Public result pages pick the tournament from the URL."""

    def request_for(self, slug):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        request.resolver_match = MagicMock(kwargs={"t_slug": slug})
        return request

    def test_slug_selects_that_tournament(self):
        Tournament.objects.create(name="Full", slug="full", ranking_unrounded_tsp=True)
        self.assertEqual(ScoreDisplay(request=self.request_for("full")).score, 3)

    def test_legacy_tournament_keeps_one_decimal(self):
        Tournament.objects.create(name="Old", slug="old", ranking_unrounded_tsp=False)
        self.assertEqual(ScoreDisplay(request=self.request_for("old")).score, 1)

    def test_unknown_slug_is_legacy(self):
        self.assertEqual(ScoreDisplay(request=self.request_for("nope")).score, 1)


class TeamsTimezoneTests(TestCase):
    def test_legacy_and_missing_timezones_on_the_same_page(self):
        tournament = Tournament.objects.create(
            name="Open", slug="open", results_access=Tournament.RESULTS_PUBLIC
        )
        Event.objects.create(
            tournament=tournament,
            name="Opening",
            public=True,
            time_start=datetime(2026, 7, 1, 12, tzinfo=UTC),
            time_end=datetime(2026, 7, 1, 13, tzinfo=UTC),
        )
        for name, zone in [
            ("Canada", "Canada/Eastern"),
            ("India", "Asia/Calcutta"),
            ("Missing", None),
            ("Unspecified", ""),
            ("Unknown", "Invalid/Zone"),
        ]:
            Origin.objects.create(
                tournament=tournament,
                name=name,
                timezone=zone,
                publish_participation=True,
            )

        response = self.client.get(reverse("result:teams", args=[tournament.slug]))

        self.assertContains(response, "<td>Canada/Eastern</td>")
        self.assertContains(response, "Jul 1 08:00")
        self.assertContains(response, "<td>Asia/Calcutta</td>")
        self.assertContains(response, "Jul 1 17:30")
        # The UTC reference row and three teams without a usable time zone.
        self.assertContains(response, "<td>UTC</td>", count=4)
        self.assertContains(response, "Jul 1 12:00", count=4)
