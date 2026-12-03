"""SMS gateway endpoints. `inbound/` is for the gateway (shared-secret header, 404 unless switched on); the rest is for headquarters and
commanders (sms.view / sms.manage, narrowed to their unit scope)."""
import hmac
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.concurrency import VersionConflict, require_version
from apps.core.errors import field_error
from apps.core.params import json_body
from apps.organization.models import OrganizationalUnit
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from apps.organization import profiles as org_profiles

from . import commands as cmd
from . import gateway, services
from . import recall as rc
from .models import SmsMessage, SmsRecall, SmsRecallRecipient, SmsSender, SmsStrengthReport


def enabled():
    return bool(getattr(settings, "SMS_ENABLED", False)) and len(getattr(settings, "SMS_GATEWAY_TOKEN", "")) >= 24


class InboundView(APIView):
    """POST from the SMS gateway. Header `X-SMS-Token: <SMS_GATEWAY_TOKEN>`. Body (JSON or form) with the sender as `from` (or `From`,
    `sender`), the text as `text` (or `Body`, `message`) and optionally an `id`. Answers {"reply": "..."}; with SMS_BACKEND=http the reply is
    also sent by SMS."""

    authentication_classes = []
    permission_classes = [AllowAny]
    parser_classes = [JSONParser, FormParser]
    throttle_scope = "integration"

    def post(self, request):
        given = request.headers.get("X-SMS-Token", "")
        if not enabled() or not hmac.compare_digest(given.encode(), settings.SMS_GATEWAY_TOKEN.encode()):
            raise Http404
        d = request.data if hasattr(request.data, "get") else {}
        phone = d.get("from") or d.get("From") or d.get("sender") or ""
        text = d.get("text") or d.get("Body") or d.get("message") or ""
        reply = services.handle_inbound(phone, text, d.get("id") or d.get("MessageSid") or "")
        if reply:
            gateway.send(cmd.normalise(phone), reply)
        return Response({"reply": reply})


def _sender_out(s):
    return {"id": str(s.pk), "phone": "+" + s.phone_key, "label": s.label, "active": s.active, "created_at": s.created_at, "switched_off_at": s.switched_off_at,
            "org_unit": {"id": str(s.org_unit_id), "code": s.org_unit.code, "name_en": s.org_unit.name_en, "name_so": s.org_unit.name_so}, "version": s.version}


class SmsViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"status": ("sms.view", "any"), "senders": ("sms.view", "any"), "sender_add": ("sms.manage", "any"), "sender_off": ("sms.manage", "any"),
                      "strength": ("sms.view", "any"), "messages": ("sms.view", "global"),
                      "recalls": ("sms.view", "any"), "recall_send": ("sms.manage", "any"), "recall_detail": ("sms.view", "any"),
                      "recall_remind": ("sms.manage", "any"), "recall_close": ("sms.manage", "any")}
    queryset = SmsSender.objects.none()

    @action(detail=False, methods=["get"])
    def status(self, request):
        return Response({"enabled": enabled(), "backend": getattr(settings, "SMS_BACKEND", "none"), "codes": cmd.HELP_TEXT,
                         "note": "SMS is not encrypted and sender numbers can be faked. Only counts and leave status go by SMS."})

    @action(detail=False, methods=["get"])
    def senders(self, request):
        q = scope.unit_scope_q(request.user, "sms.view", "org_unit__")
        qs = SmsSender.objects.none() if q is None else SmsSender.objects.filter(q).select_related("org_unit")
        return Response({"results": [_sender_out(s) for s in qs.order_by("-active", "org_unit__code", "label")[:500]]})

    @action(detail=False, methods=["post"], url_path="senders/add")
    def sender_add(self, request):
        """{org_unit, phone, label?}: registers a phone to report that unit's strength by SMS."""
        d = json_body(request)
        unit = OrganizationalUnit.objects.filter(pk=d.get("org_unit")).first() if _is_uuid(d.get("org_unit")) else None
        if unit is None or not scope.can(request.user, "sms.manage", unit=unit):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        key = cmd.normalise(d.get("phone"))
        if len(key) < 9:
            raise field_error("phone", "invalid", "Enter the full phone number with country code.")
        try:
            with transaction.atomic():
                s = SmsSender.objects.create(phone_key=key, org_unit=unit, label=str(d.get("label") or "").strip()[:100], created_by_username=request.user.username)
        except IntegrityError:
            raise field_error("phone", "in_use", "That phone is already registered.")
        record("sms.sender_add", request=request, entity_type="sms_sender", entity_id=s.pk, metadata={"unit": unit.code})
        return Response(_sender_out(s), status=201)

    @action(detail=True, methods=["post"], url_path="senders/off")
    def sender_off(self, request, pk=None):
        d = json_body(request)
        with transaction.atomic():
            s = SmsSender.objects.select_for_update().select_related("org_unit").filter(pk=pk).first()
            if s is None or not scope.can(request.user, "sms.manage", unit=s.org_unit):
                raise Http404
            if s.version != require_version(d):
                raise VersionConflict()
            if s.active:
                s.active, s.switched_off_at, s.version = False, timezone.now(), s.version + 1
                s.save()
                record("sms.sender_off", request=request, entity_type="sms_sender", entity_id=s.pk)
        return Response(_sender_out(s))

    @action(detail=False, methods=["get"])
    def strength(self, request):
        """?date=YYYY-MM-DD (default today): for each unit reached by a registered sender in the caller's scope, the latest count received that
        day, and the units that have not reported. Unverified: it is what the post said by SMS."""
        from datetime import date
        try:
            day = date.fromisoformat(request.query_params.get("date") or timezone.localdate().isoformat())
        except ValueError:
            raise field_error("date", "invalid_date", "Use a date like 2026-03-01.")
        q = scope.unit_scope_q(request.user, "sms.view", "org_unit__")
        if q is None:
            return Response({"date": day, "reported": [], "not_reported": []})
        senders = SmsSender.objects.filter(q, active=True).select_related("org_unit")
        units = {s.org_unit_id: s.org_unit for s in senders}
        reports = {r.org_unit_id: r for r in SmsStrengthReport.objects.filter(q, report_date=day, superseded_at__isnull=True).select_related("org_unit", "sender")}
        reg = {u: Personnel.objects.filter(org_unit__path__startswith=unit.path).exclude(status__in=NOT_SERVING).count() for u, unit in units.items()}
        record_read(request, "sms.read_strength", entity_type="sms_strength", count=len(reports))
        return Response({"date": day,
                         "reported": [{"org_unit": {"id": str(r.org_unit_id), "code": r.org_unit.code, "name_en": r.org_unit.name_en, "name_so": r.org_unit.name_so},
                                       "present": r.present, "absent": r.absent, "on_leave": r.on_leave, "on_register": reg.get(r.org_unit_id), "received_at": r.received_at,
                                       "from": r.sender.label} for r in reports.values()],
                         "not_reported": [{"id": str(u), "code": unit.code, "name_en": unit.name_en, "name_so": unit.name_so} for u, unit in units.items() if u not in reports],
                         "note": "Reported by SMS and not verified against attendance."})

    @action(detail=False, methods=["get"])
    def recalls(self, request):
        """Recalls for units in the caller's scope, newest first (last 50), with reply counts."""
        q = scope.unit_scope_q(request.user, "sms.view", "org_unit__")
        qs = SmsRecall.objects.none() if q is None else SmsRecall.objects.filter(q).select_related("org_unit")
        rows = list(qs.order_by("-created_at")[:50])
        by = {r.pk: [] for r in rows}
        for x in SmsRecallRecipient.objects.filter(recall__in=rows).only("recall_id", "replied_at", "send_status"):
            by[x.recall_id].append(x)
        record_read(request, "sms.read_recalls", entity_type="sms_recall", count=len(rows))
        return Response({"ready": sending_ready(), "max_people": MAX_RECALL_PEOPLE,
                         "results": [_recall_out(r, _recall_summary(r, by[r.pk])) for r in rows],
                         "note": "SMS is not encrypted and sender numbers can be faked. Do not put anything sensitive in the message. A reply means it came "
                                 "from the number on record, not that the person sent it."})

    @action(detail=False, methods=["post"], url_path="recalls/send")
    def recall_send(self, request):
        """{org_unit, body}: send a recall to every serving person in the unit (and below) who has a phone number. Up to 150 people."""
        d = json_body(request)
        unit = OrganizationalUnit.objects.filter(pk=d.get("org_unit")).first() if _is_uuid(d.get("org_unit")) else None
        if unit is None or not scope.can(request.user, "sms.manage", unit=unit):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        body = " ".join(str(d.get("body") or "").split())
        if not body or len(body) > rc.MAX_BODY:
            raise field_error("body", "invalid", f"Write a message of up to {rc.MAX_BODY} characters.")
        if not sending_ready():
            raise field_error("org_unit", "not_ready", "Outgoing SMS is not set up on this server, so nothing would be sent.")
        people = list(org_profiles.apply_roster_gate(request.user, Personnel.objects.filter(org_unit__path__startswith=unit.path)
                                                     .exclude(status__in=NOT_SERVING)).order_by("full_name", "id")[:MAX_RECALL_PEOPLE + 1])
        if not people:
            raise field_error("org_unit", "empty", "No serving people were found in that unit.")
        if len(people) > MAX_RECALL_PEOPLE:
            raise field_error("org_unit", "too_many", f"That unit has more than {MAX_RECALL_PEOPLE} people. Send to a smaller unit, one at a time.")
        import random
        pick = random.SystemRandom().choice
        open_codes = set(SmsRecall.objects.filter(closed_at__isnull=True).values_list("code", flat=True))
        code = next((c for c in (rc.new_code(pick) for _ in range(50)) if c not in open_codes), None)
        if code is None:
            raise field_error("body", "busy", "Too many recalls are open. Close one first.")
        with transaction.atomic():
            recall = SmsRecall.objects.create(org_unit=unit, body=body, code=code, created_by_username=request.user.username)
            recs = SmsRecallRecipient.objects.bulk_create([
                SmsRecallRecipient(recall=recall, personnel=p, phone_key=p.phone_key if len(p.phone_key or "") >= 9 else "",
                                   send_status="queued" if len(p.phone_key or "") >= 9 else "no_phone") for p in people])
        sent = _send_to(recall, [r for r in recs if r.send_status == "queued"], rc.message_text(body, code))
        record("sms.recall_send", request=request, entity_type="sms_recall", entity_id=recall.pk, metadata={"unit": unit.code, "people": len(recs), "sent": sent})
        recall = SmsRecall.objects.select_related("org_unit").get(pk=recall.pk)
        return Response(_recall_out(recall, _recall_summary(recall)), status=201)

    @action(detail=True, methods=["get"], url_path="recall")
    def recall_detail(self, request, pk=None):
        """One recall with every person's state, so a commander can see who has not answered."""
        r = _recall_in_scope(request, pk, "sms.view")
        rows = list(r.recipients.select_related("personnel").order_by("personnel__full_name"))
        out = [{"id": str(x.pk), "personnel": {"id": str(x.personnel_id), "full_name": x.personnel.full_name, "service_number": x.personnel.service_number or ""},
                "state": rc.state({"replied_at": x.replied_at, "send_status": x.send_status}), "replied_at": x.replied_at} for x in rows]
        order = {"awaiting": 0, "failed": 1, "no_phone": 2, "replied": 3}
        out.sort(key=lambda o: (order[o["state"]], o["personnel"]["full_name"]))
        record_read(request, "sms.read_recall", entity_type="sms_recall", entity_id=r.pk, count=len(out))
        return Response({**_recall_out(r, _recall_summary(r, rows)), "people": out})

    @action(detail=True, methods=["post"], url_path="recall/remind")
    def recall_remind(self, request, pk=None):
        """Send the message again to people who were sent it and have not answered. Not more than once every 10 minutes."""
        r = _recall_in_scope(request, pk, "sms.manage")
        if r.closed_at:
            raise field_error("id", "closed", "This recall is closed.")
        if not sending_ready():
            raise field_error("id", "not_ready", "Outgoing SMS is not set up on this server, so nothing would be sent.")
        if r.last_reminder_at and r.last_reminder_at > timezone.now() - timedelta(minutes=REMIND_AFTER_MINUTES):
            raise field_error("id", "too_soon", f"Wait {REMIND_AFTER_MINUTES} minutes between reminders.")
        pending = list(r.recipients.filter(replied_at__isnull=True, send_status__in=["sent", "failed"]).exclude(phone_key=""))
        SmsRecall.objects.filter(pk=r.pk).update(last_reminder_at=timezone.now())
        sent = _send_to(r, pending, rc.reminder_text(r.body, r.code))
        record("sms.recall_remind", request=request, entity_type="sms_recall", entity_id=r.pk, metadata={"to": len(pending), "sent": sent})
        r.refresh_from_db()
        return Response(_recall_out(r, _recall_summary(r)))

    @action(detail=True, methods=["post"], url_path="recall/close")
    def recall_close(self, request, pk=None):
        r = _recall_in_scope(request, pk, "sms.manage")
        if r.closed_at is None:
            SmsRecall.objects.filter(pk=r.pk).update(closed_at=timezone.now())
            record("sms.recall_close", request=request, entity_type="sms_recall", entity_id=r.pk)
            r.refresh_from_db()
        return Response(_recall_out(r, _recall_summary(r)))

    @action(detail=False, methods=["get"])
    def messages(self, request):
        """The last 200 messages (headquarters only), for troubleshooting."""
        rows = SmsMessage.objects.all()[:200]
        record_read(request, "sms.read_messages", entity_type="sms_message", count=len(rows))
        return Response({"results": [{"at": m.created_at, "direction": m.direction, "phone": "+" + m.phone_key, "command": m.command, "status": m.status, "note": m.note,
                                      "body": m.body} for m in rows]})


MAX_RECALL_PEOPLE = 150  # the messages go out one after another inside the request, so a recall is limited to a unit this size
REMIND_AFTER_MINUTES = 10


def sending_ready():
    """A recall is refused unless messages can really be sent: SMS is on and the http backend is set up. Otherwise a commander could believe
    people had been told when nothing left the server."""
    return enabled() and getattr(settings, "SMS_BACKEND", "none") == "http" and bool(getattr(settings, "SMS_HTTP_URL", ""))


def _recall_summary(recall, rows=None):
    rows = rows if rows is not None else list(recall.recipients.all())
    return rc.summarise([{"replied_at": r.replied_at, "send_status": r.send_status} for r in rows])


def _recall_out(recall, summary):
    u = recall.org_unit
    return {"id": str(recall.pk), "org_unit": {"id": str(u.pk), "code": u.code, "name_en": u.name_en, "name_so": u.name_so}, "body": recall.body,
            "code": recall.code, "created_at": recall.created_at, "created_by": recall.created_by_username, "closed_at": recall.closed_at,
            "last_reminder_at": recall.last_reminder_at, "summary": summary}


def _recall_in_scope(request, pk, code):
    r = SmsRecall.objects.select_related("org_unit").filter(pk=pk).first() if _is_uuid(pk) else None
    if r is None or not scope.can(request.user, code, unit=r.org_unit):
        raise Http404
    return r


def _send_to(recall, recipients, text):
    """Send `text` to each recipient with a phone. Records the outcome per person. Returns the number sent."""
    sent = 0
    for rec in recipients:
        m = gateway.send(rec.phone_key, text)
        ok = m.status == "sent"
        SmsRecallRecipient.objects.filter(pk=rec.pk).update(send_status="sent" if ok else "failed", sent_at=timezone.now() if ok else rec.sent_at)
        sent += ok
    return sent


def _is_uuid(v):
    import uuid
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, TypeError, AttributeError):
        return False
