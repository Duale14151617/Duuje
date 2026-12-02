"""SMS gateway endpoints. `inbound/` is for the gateway (shared-secret header, 404 unless switched on); the rest is for headquarters and
commanders (sms.view / sms.manage, narrowed to their unit scope)."""
import hmac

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

from . import commands as cmd
from . import gateway, services
from .models import SmsMessage, SmsSender, SmsStrengthReport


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
                      "strength": ("sms.view", "any"), "messages": ("sms.view", "global")}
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
    def messages(self, request):
        """The last 200 messages (headquarters only), for troubleshooting."""
        rows = SmsMessage.objects.all()[:200]
        record_read(request, "sms.read_messages", entity_type="sms_message", count=len(rows))
        return Response({"results": [{"at": m.created_at, "direction": m.direction, "phone": "+" + m.phone_key, "command": m.command, "status": m.status, "note": m.note,
                                      "body": m.body} for m in rows]})


def _is_uuid(v):
    import uuid
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, TypeError, AttributeError):
        return False
