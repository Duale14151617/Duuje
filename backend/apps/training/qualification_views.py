"""Qualification currency: the catalogue (training.configure), who holds what (training.manage over the person's unit) and the report of who is
out of date (training.view, narrowed to the caller's scope and the restricted-department gate). Rules are in qualifications.py. Every change
and every read is audited. It flags for a person to look at; it never changes a duty or an assignment."""
from datetime import date

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.errors import field_error
from apps.core.params import json_body, uuid_param
from apps.organization import profiles as org_profiles
from apps.organization.models import OrganizationalUnit
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from . import qualifications as qual
from .models import PersonQualification, Qualification

MAX_PEOPLE = 20000
MAX_ROWS = 500


def _uid(v):
    import uuid
    try:
        return uuid.UUID(str(v))
    except (ValueError, TypeError, AttributeError):
        return None


def _date(d, name, required=False):
    v = d.get(name)
    if v in (None, ""):
        if required:
            raise field_error(name, "required", "Enter a date.")
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise field_error(name, "invalid", "Use the date format YYYY-MM-DD.")


def _q_out(q):
    return {"id": str(q.pk), "code": q.code, "name_en": q.name_en, "name_so": q.name_so, "valid_months": q.valid_months, "required": q.required, "active": q.active}


def _h_out(h, today):
    return {"id": str(h.pk), "personnel": {"id": str(h.personnel_id), "full_name": h.personnel.full_name, "service_number": h.personnel.service_number or ""},
            "qualification": {"id": str(h.qualification_id), "code": h.qualification.code, "name_en": h.qualification.name_en, "name_so": h.qualification.name_so},
            "awarded_on": h.awarded_on.isoformat(), "expires_on": h.expires_on.isoformat() if h.expires_on else None, "ref": h.ref, "note": h.note,
            "revoked_at": h.revoked_at.isoformat() if h.revoked_at else None,
            "state": qual.hold_state({"expires_on": h.expires_on, "revoked": bool(h.revoked_at)}, today)}


def people_in_scope(user, code="training.view", unit_id=None):
    q = scope.unit_scope_q(user, code, "org_unit__")
    if q is None:
        return Personnel.objects.none()
    qs = org_profiles.apply_roster_gate(user, Personnel.objects.filter(q))
    if unit_id:
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first()
        qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
    return qs


def currency_result(user, unit_id=None, warn_days=qual.WARN_DAYS, qualification_id=None, show=100):
    """The currency analysis for serving people `user` may see. Shared by the page and the weekly digest."""
    today = timezone.localdate()
    people_qs = people_in_scope(user, "training.view", unit_id).exclude(status__in=NOT_SERVING)
    people = [{"id": str(p.pk), "full_name": p.full_name, "service_number": p.service_number or "", "unit": p.org_unit.code}
              for p in people_qs.select_related("org_unit").order_by("org_unit__path", "full_name", "id")[:MAX_PEOPLE]]
    qs = Qualification.objects.filter(active=True)
    if qualification_id:
        qs = qs.filter(pk=qualification_id)
    quals = [{"id": str(q.pk), "code": q.code, "name": q.name_en, "required": q.required} for q in qs.order_by("code")]
    holds = [{"personnel": str(h.personnel_id), "qualification": str(h.qualification_id), "expires_on": h.expires_on, "revoked": bool(h.revoked_at)}
             for h in PersonQualification.objects.filter(personnel_id__in=[p["id"] for p in people], qualification__in=qs).only(
                 "personnel_id", "qualification_id", "expires_on", "revoked_at")]
    return qual.evaluate(people, quals, holds, today, warn_days, show)


class QualificationViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"list": ("training.view", "any"), "catalogue_save": ("training.configure", "global"), "report": ("training.view", "any"),
                      "holdings": ("training.view", "any"), "award": ("training.manage", "any"), "revoke": ("training.manage", "any")}
    queryset = Qualification.objects.none()

    def list(self, request):
        """The catalogue (active first)."""
        return Response({"results": [_q_out(q) for q in Qualification.objects.order_by("-active", "code")]})

    @action(detail=False, methods=["post"], url_path="catalogue/save")
    def catalogue_save(self, request):
        """{id?, code, name_en, name_so?, valid_months?, required?, active?}: add or change a qualification in the catalogue."""
        d = json_body(request)
        code = str(d.get("code") or "").strip().upper()[:30]
        name_en = str(d.get("name_en") or "").strip()[:120]
        if not code or not name_en:
            raise field_error("code" if not code else "name_en", "required", "Enter a code and an English name.")
        try:
            months = int(d.get("valid_months") or 0)
        except (TypeError, ValueError):
            raise field_error("valid_months", "invalid", "Enter a whole number of months.")
        if not 0 <= months <= 120:
            raise field_error("valid_months", "out_of_range", "Enter 0 to 120 months.")
        f = {"code": code, "name_en": name_en, "name_so": str(d.get("name_so") or "").strip()[:120], "valid_months": months,
             "required": bool(d.get("required")), "active": d.get("active", True) is not False}
        try:
            with transaction.atomic():
                existing = Qualification.objects.filter(pk=_uid(d.get("id"))).first() if d.get("id") else None
                if existing:
                    for k, v in f.items():
                        setattr(existing, k, v)
                    existing.save()
                    q, created = existing, False
                else:
                    q, created = Qualification.objects.create(**f), True
        except IntegrityError:
            raise field_error("code", "duplicate", "That code is already used.")
        record("training.qualification_save", request=request, entity_type="qualification", entity_id=q.pk, metadata={"created": created, "code": q.code, "required": q.required})
        return Response(_q_out(q), status=201 if created else 200)

    @action(detail=False, methods=["get"])
    def report(self, request):
        """?org_unit=<id> &warn_days=<1-365> &qualification=<id>. Who is out of date, and who is missing a required qualification."""
        try:
            warn = max(1, min(365, int(request.query_params.get("warn_days") or qual.WARN_DAYS)))
        except ValueError:
            warn = qual.WARN_DAYS
        res = currency_result(request.user, uuid_param(request, "org_unit"), warn, uuid_param(request, "qualification"))
        record_read(request, "training.read_qualification_currency", entity_type="qualification", count=len(res["flagged"]))
        return Response({**res, "warn_days": warn,
                         "note": "A flag asks a person to look. A person with no record for a required qualification is shown as missing: the record may "
                                 "simply not have been entered yet."})

    @action(detail=False, methods=["get"])
    def holdings(self, request):
        """?person=<id> &qualification=<id>: the recorded qualifications (capped at 500)."""
        today = timezone.localdate()
        qs = PersonQualification.objects.filter(personnel__in=people_in_scope(request.user)).select_related("personnel", "qualification")
        person, q = uuid_param(request, "person"), uuid_param(request, "qualification")
        if person:
            qs = qs.filter(personnel_id=person)
        if q:
            qs = qs.filter(qualification_id=q)
        rows = [_h_out(h, today) for h in qs.order_by("personnel__full_name", "qualification__code")[:MAX_ROWS]]
        record_read(request, "training.read_qualification_holdings", entity_type="qualification", count=len(rows))
        return Response({"results": rows, "limited": len(rows) >= MAX_ROWS})

    @action(detail=False, methods=["post"])
    def award(self, request):
        """{personnel, qualification, awarded_on, expires_on?, ref?, note?}: record or renew. With no expiry given, the qualification's usual validity is used."""
        d = json_body(request)
        pid, qid = _uid(d.get("personnel")), _uid(d.get("qualification"))
        person = Personnel.objects.select_related("org_unit").filter(pk=pid).first() if pid else None
        if person is None or not scope.can(request.user, "training.manage", unit=person.org_unit):
            raise field_error("personnel", "out_of_scope", "That person is outside your scope.")
        if person.status in NOT_SERVING:
            raise field_error("personnel", "not_serving", "This person has left the service.")
        q = Qualification.objects.filter(pk=qid, active=True).first() if qid else None
        if q is None:
            raise field_error("qualification", "invalid", "Choose a qualification.")
        awarded = _date(d, "awarded_on", required=True)
        expires = qual.expiry_for(awarded, q.valid_months, _date(d, "expires_on"))
        if expires and expires < awarded:
            raise field_error("expires_on", "before_award", "The expiry cannot be before the award date.")
        f = {"awarded_on": awarded, "expires_on": expires, "ref": str(d.get("ref") or "").strip()[:80], "note": str(d.get("note") or "").strip()[:300]}
        try:
            with transaction.atomic():
                live = PersonQualification.objects.select_for_update().filter(personnel=person, qualification=q, revoked_at__isnull=True).first()
                if live:
                    for k, v in f.items():
                        setattr(live, k, v)
                    live.save()
                    created = False
                else:
                    live = PersonQualification.objects.create(personnel=person, qualification=q, created_by_username=request.user.username, **f)
                    created = True
        except IntegrityError:
            raise field_error("qualification", "duplicate", "This person already has a live record for that qualification.")
        record("training.qualification_award", request=request, entity_type="qualification", entity_id=live.pk,
               metadata={"created": created, "code": q.code, "expires_on": expires.isoformat() if expires else None})
        live = PersonQualification.objects.select_related("personnel", "qualification").get(pk=live.pk)
        return Response(_h_out(live, timezone.localdate()), status=201 if created else 200)

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        """{reason}: end a person's qualification. The row stays (revoked); a new one can be recorded afterwards."""
        h = PersonQualification.objects.filter(pk=_uid(pk), personnel__in=people_in_scope(request.user, "training.manage")).select_related("personnel__org_unit", "qualification").first()
        if h is None or not scope.can(request.user, "training.manage", unit=h.personnel.org_unit):
            raise field_error("id", "not_found", "That record was not found in your scope.")
        reason = str(json_body(request).get("reason") or "").strip()[:300]
        if not reason:
            raise field_error("reason", "required", "Give a reason.")
        if h.revoked_at is None:
            h.revoked_at, h.revoked_reason = timezone.now(), reason
            h.save(update_fields=["revoked_at", "revoked_reason", "updated_at"])
            record("training.qualification_revoke", request=request, entity_type="qualification", entity_id=h.pk, metadata={"code": h.qualification.code})
        return Response(_h_out(h, timezone.localdate()))
