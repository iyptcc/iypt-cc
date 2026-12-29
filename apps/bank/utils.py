from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.registration.models import AttendeePropertyValue
from apps.team.models import Team, TeamRole

from .models import Payment, PropertyFee


def get_subpayments(payments):
    inp = []
    pend = 0
    amt = 0
    for p in payments:
        amt += p.amount
        if not p.cleared_at and not p.aborted_at:
            pend += p.amount
        subpayments = []
        sp = p
        print(p.payment_set.all())
        while sp.payment_set.exists():
            sp = sp.payment_set.first()
            subpayments.append(sp)
            if sp.aborted_at:
                amt -= sp.amount
            if not sp.cleared_at and not sp.aborted_at:
                pend += sp.amount

        inp.append({"payment": p, "subpayments": subpayments})

    return inp, amt, pend


def expected_fees(team):
    fees = []
    # team fee
    if team.tournament.fee_team:
        fees.append(
            {
                "name": "Team fee for %s" % team.origin.name,
                "amount": team.origin.team_fee or team.tournament.fee_team,
                "type": Payment.TEAM,
            }
        )
    # role fee
    for ass in team.teammember_set.filter(role__type=TeamRole.ASSOCIATED):
        for pr in ass.attendee.roles.all():
            if pr.fee:
                fees.append(
                    {
                        "name": "%s fee for %s"
                        % (pr.get_type_display(), ass.attendee.full_name),
                        "amount": pr.fee,
                        "type": Payment.ROLE,
                        "role": pr,
                        "attendee": ass.attendee,
                    }
                )
    # property fee
    for att in team.members.all():
        for pf in PropertyFee.objects.filter(tournament=team.tournament):
            alltrue = True
            for trues in pf.if_true.all():
                try:
                    apv = AttendeePropertyValue.objects.filter(
                        property=trues, attendee=att
                    ).last()
                    value = getattr(apv, apv.field_name[trues.type])
                    if value != True:
                        alltrue = False
                except:
                    alltrue = False
            allfalse = True
            for falses in pf.if_not_true.all():
                try:
                    apv = AttendeePropertyValue.objects.filter(
                        property=falses, attendee=att
                    ).last()
                    value = getattr(apv, apv.field_name[falses.type])
                    if value != False:
                        allfalse = False
                except:
                    pass
            if alltrue and allfalse:
                fees.append(
                    {
                        "name": "%s fee for %s" % (pf.name, att.full_name),
                        "amount": pf.fee,
                        "type": Payment.PROPERTY,
                        "attendee": att,
                        "property": pf,
                    }
                )

    return fees


def invoiced_payment(fee, team):
    """The payment request that already bills this fee, or None.

    A fee is one entry of expected_fees(team). Requests on any account count,
    so that a fee is not invoiced once per account. Aborted requests do not
    count, so that a fee can be invoiced again after its request was aborted.
    """
    payments = Payment.objects.filter(ref_type=fee["type"], aborted_at__isnull=True)
    if fee["type"] == Payment.TEAM:
        payments = payments.filter(ref_team=team)
    elif fee["type"] == Payment.ROLE:
        payments = payments.filter(ref_role=fee["role"], ref_attendee=fee["attendee"])
    elif fee["type"] == Payment.PROPERTY:
        payments = payments.filter(
            ref_property=fee["property"], ref_attendee=fee["attendee"]
        )
    else:
        return None
    return payments.order_by("id").first()


def request_fees(team, fees, sender, receiver, created_by):
    """Create a payment request for every fee that is not invoiced yet.

    Returns the created payments and the fees that were left out because they
    are already invoiced. The team is locked meanwhile, so that two requests
    sent at the same time (double click, two managers) cannot both invoice
    the same fee.
    """
    created = []
    skipped = []
    with transaction.atomic():
        Team.objects.select_for_update().get(pk=team.pk)
        for fee in fees:
            if invoiced_payment(fee, team):
                skipped.append(fee)
                continue

            duedate = team.tournament.bank_default_due
            if (
                duedate < timezone.now()
                and team.tournament.bank_default_contingency_days is not None
            ):
                duedate = timezone.now() + timedelta(
                    days=team.tournament.bank_default_contingency_days
                )

            py = Payment(
                sender=sender,
                created_by=created_by,
                amount=fee["amount"],
                reference=fee["name"],
                ref_type=fee["type"],
                receiver=receiver,
                due_at=duedate,
            )
            if fee["type"] == Payment.TEAM:
                py.ref_team = team
            elif fee["type"] == Payment.ROLE:
                py.ref_role = fee["role"]
                py.ref_attendee = fee["attendee"]
            elif fee["type"] == Payment.PROPERTY:
                py.ref_property = fee["property"]
                py.ref_attendee = fee["attendee"]
            py.save()
            created.append(py)

    return created, skipped


def expected_person_fees(attendee):
    fees = []

    # role fee
    for pr in attendee.roles.all():
        if pr.fee:
            fees.append(
                {
                    "name": "%s fee for %s"
                    % (pr.get_type_display(), attendee.full_name),
                    "amount": pr.fee,
                }
            )
    # property fee
    for pf in PropertyFee.objects.filter(tournament=attendee.tournament):
        alltrue = True
        for trues in pf.if_true.all():
            try:
                apv = AttendeePropertyValue.objects.filter(
                    property=trues, attendee=attendee
                ).last()
                value = getattr(apv, apv.field_name[trues.type])
                if value != True:
                    alltrue = False
            except:
                alltrue = False
        allfalse = True
        for falses in pf.if_not_true.all():
            try:
                apv = AttendeePropertyValue.objects.filter(
                    property=falses, attendee=attendee
                ).last()
                value = getattr(apv, apv.field_name[falses.type])
                if value != False:
                    allfalse = False
            except:
                pass
        if alltrue and allfalse:
            fees.append(
                {
                    "name": "%s fee for %s" % (pf.name, attendee.full_name),
                    "amount": pf.fee,
                }
            )

    return fees
