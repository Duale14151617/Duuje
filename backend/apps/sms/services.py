"""Handling one inbound SMS (see commands.py for the codes and why they are limited). Everything is audited; failures never leak why."""
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.audit.services import record
from apps.leave.models import LeaveRequest
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from . import commands as cmd
from . import recall as rc
from .models import SmsMessage, SmsRecallRecipient, SmsSender, SmsStrengthReport

PER_PHONE_PER_HOUR = 20
STRENGTH_TOLERANCE = 1.5  # a report may be at most this many times the unit's people on the register


def handle_inbound(phone, body, provider_ref=""):
    """Returns the reply text (possibly empty, for a flood-limited sender). Always records the message."""
    key = cmd.normalise(phone)
    text = cmd.clean_body(body)
    msg = SmsMessage.objects.create(direction="in", phone_key=key, body=text, provider_ref=str(provider_ref)[:80])
    recent = SmsMessage.objects.filter(direction="in", phone_key=key, created_at__gte=timezone.now() - timedelta(hours=1)).count()
    if not key or recent > PER_PHONE_PER_HOUR:
        SmsMessage.objects.filter(pk=msg.pk).update(status="rejected", note="rate limit" if key else "no number")
        return ""
    command, args, error = cmd.parse(text)
    if command is None:
        SmsMessage.objects.filter(pk=msg.pk).update(status="rejected", note="unknown")
        return cmd.REPLY_UNKNOWN
    if error:
        SmsMessage.objects.filter(pk=msg.pk).update(command=command, status="rejected", note=error)
        return cmd.HELP_TEXT
    if command == "HELP":
        reply, note = cmd.HELP_TEXT, ""
    elif command == "STR":
        reply, note = _strength(key, args)
    elif command == "HERE":
        reply, note = _here(key, args[0], args[1])
    else:
        reply, note = _leave(key, args[0])
    ok = note == ""
    SmsMessage.objects.filter(pk=msg.pk).update(command=command, status="handled" if ok else "rejected", note=note)
    record("sms.inbound", actor=None, entity_type="sms", entity_id=msg.pk, outcome="success" if ok else "denied", metadata={"command": command})
    return reply


@transaction.atomic
def _strength(key, nums):
    sender = SmsSender.objects.select_related("org_unit").filter(phone_key=key, active=True).first()
    if sender is None:
        return cmd.REPLY_DENIED, "unregistered sender"
    present, absent, leave = nums
    registered = Personnel.objects.filter(org_unit__path__startswith=sender.org_unit.path).exclude(status__in=NOT_SERVING).count()
    if registered and present + absent + leave > registered * STRENGTH_TOLERANCE + 5:
        return "Numbers look too high for this unit. Check and send again.", "implausible total"
    today = timezone.localdate()
    now = timezone.now()
    SmsStrengthReport.objects.filter(org_unit=sender.org_unit, report_date=today, superseded_at__isnull=True).update(superseded_at=now)
    SmsStrengthReport.objects.create(org_unit=sender.org_unit, sender=sender, report_date=today, present=present, absent=absent, on_leave=leave)
    return cmd.str_reply(sender.org_unit.code, present, absent, leave, today), ""


def _leave(key, service_number):
    tail = cmd.last_digits(key)
    person = None
    if tail:
        person = (Personnel.objects.filter(service_number__iexact=service_number, phone_key__endswith=tail).exclude(status__in=NOT_SERVING).first())
    if person is None:
        return cmd.REPLY_DENIED, "no match"
    today = timezone.localdate()
    rows = list(LeaveRequest.objects.filter(personnel=person, start_date__lte=today + timedelta(days=90), end_date__gte=today - timedelta(days=60))
                .order_by("-start_date").values_list("status", "start_date", "end_date")[:3])
    return cmd.leave_reply(rows), ""


RECALL_WINDOW_HOURS = 72  # a reply to a recall counts for this long after it was sent


def _here(key, code, service_number):
    """A reply to a recall. Matched to ONE person on the recall list by the number it came from; anything else gets the same generic answer."""
    since = timezone.now() - timedelta(hours=RECALL_WINDOW_HOURS)
    rows = list(SmsRecallRecipient.objects.select_related("personnel").filter(recall__code=code, recall__closed_at__isnull=True, recall__created_at__gte=since)
                .exclude(send_status="no_phone"))
    # one code is open for at most one recall at a time (the sender makes sure), so these rows belong to one recall
    hit = rc.match_reply([{"id": r.pk, "phone": r.phone_key, "service_number": r.personnel.service_number} for r in rows], key, service_number)
    if hit is None:
        return cmd.REPLY_DENIED, "no match"
    SmsRecallRecipient.objects.filter(pk=hit, replied_at__isnull=True).update(replied_at=timezone.now())
    return "Thank you. Your reply was received.", ""
