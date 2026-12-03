"""Driver authorisation: who may drive which vehicle category, until when, and which vehicles are assigned to someone who may not.

The rules are in driverauth.py. Reading needs vehicles.view and is narrowed to the caller's unit scope (and the restricted-department
gate); changing needs vehicles.edit over the person's unit. Every change and every read is audited. Nothing here blocks an assignment:
it flags one for a person to look at.
"""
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

from . import driverauth
from .models import DriverAuthorisation, Vehicle, VehicleCategory
from .views import _uid

MAX_ROWS = 500
MAX_VEHICLES = 5000


def _day(d, name, required=False):
    v = d.get(name)
    if v in (None, ""):
        if required:
            raise field_error(name, "required", "Enter a date.")
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise field_error(name, "invalid", "Use the date format YYYY-MM-DD.")


def _out(a, today):
    p, c = a.personnel, a.category
    return {"id": str(a.pk), "personnel": {"id": str(p.pk), "full_name": p.full_name, "service_number": p.service_number or ""},
            "category": {"id": str(c.pk), "code": c.code, "name_en": c.name_en, "name_so": c.name_so},
            "licence_ref": a.licence_ref, "issued_on": a.issued_on.isoformat() if a.issued_on else None,
            "expires_on": a.expires_on.isoformat() if a.expires_on else None, "note": a.note,
            "revoked_at": a.revoked_at.isoformat() if a.revoked_at else None, "revoked_reason": a.revoked_reason,
            "state": driverauth.auth_state({"expires_on": a.expires_on, "revoked": bool(a.revoked_at)}, today)}


def people_in_scope(user):
    """Personnel the caller may see through vehicles.view, with the restricted-department gate applied."""
    q = scope.unit_scope_q(user, "vehicles.view", "org_unit__")
    if q is None:
        return Personnel.objects.none()
    return org_profiles.apply_roster_gate(user, Personnel.objects.filter(q))


def driver_check_result(user, unit_id=None, warn_days=driverauth.WARN_DAYS):
    """Vehicles (with a driver named) against the drivers' authorisations, for the vehicles `user` may see. Shared by the page and the digest."""
    today = timezone.localdate()
    q = scope.unit_scope_q(user, "vehicles.view", "org_unit__")
    if q is None:
        return driverauth.evaluate([], [], today, warn_days)
    qs = Vehicle.objects.filter(q).exclude(status="decommissioned").select_related("org_unit", "category", "driver")
    if unit_id:
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first()
        qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
    vehicles = list(qs.order_by("vehicle_id")[:MAX_VEHICLES])
    rows = [{"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "category": str(v.category_id), "category_name": v.category.name_en,
             "unit": v.org_unit.code, "driver": str(v.driver_id) if v.driver_id else None, "driver_name": v.driver.full_name if v.driver_id else ""}
            for v in vehicles]
    drivers = {r["driver"] for r in rows if r["driver"]}
    auths = [{"personnel": str(a.personnel_id), "category": str(a.category_id), "expires_on": a.expires_on, "revoked": bool(a.revoked_at),
              "licence_ref": a.licence_ref}
             for a in DriverAuthorisation.objects.filter(personnel_id__in=drivers)]
    return driverauth.evaluate(rows, auths, today, warn_days)


class DriverAuthViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    permission_map = {"list": ("vehicles.view", "any"), "report": ("vehicles.view", "any"),
                      "save": ("vehicles.edit", "any"), "revoke": ("vehicles.edit", "any")}
    queryset = DriverAuthorisation.objects.none()

    def list(self, request):
        """?person=<id> &category=<id> &state=ok|expiring|expired|revoked. Newest expiry first within a person; capped at 500 rows."""
        today = timezone.localdate()
        qs = DriverAuthorisation.objects.filter(personnel__in=people_in_scope(request.user)).select_related("personnel", "category")
        person, cat = uuid_param(request, "person"), uuid_param(request, "category")
        if person:
            qs = qs.filter(personnel_id=person)
        if cat:
            qs = qs.filter(category_id=cat)
        rows = [_out(a, today) for a in qs.order_by("personnel__full_name", "category__code")[:MAX_ROWS]]
        state = request.query_params.get("state")
        if state:
            rows = [r for r in rows if r["state"] == state]
        record_read(request, "vehicle.read_driver_authorisations", entity_type="vehicle_driver_authorisation", count=len(rows))
        return Response({"results": rows, "limited": len(rows) >= MAX_ROWS})

    @action(detail=False, methods=["get"])
    def report(self, request):
        """?org_unit=<id> &warn_days=<1-180>. Vehicles with a driver named, flagged where the driver has no live authorisation for the category."""
        try:
            warn = max(1, min(180, int(request.query_params.get("warn_days") or driverauth.WARN_DAYS)))
        except ValueError:
            warn = driverauth.WARN_DAYS
        res = driver_check_result(request.user, uuid_param(request, "org_unit"), warn)
        record_read(request, "vehicle.read_driver_check", entity_type="vehicle_driver_authorisation", count=len(res["vehicles"]))
        return Response({**res, "warn_days": warn,
                         "note": "A flag asks a person to look. It never stops an assignment. A driver with no record for the category is shown as "
                                 "missing: the record may simply not have been entered yet."})

    @action(detail=False, methods=["post"])
    def save(self, request):
        """{personnel, category, licence_ref?, issued_on?, expires_on?, note?}: record or renew the person's live authorisation for the category."""
        d = json_body(request)
        pid, cid = _uid(d.get("personnel")), _uid(d.get("category"))
        person = Personnel.objects.select_related("org_unit").filter(pk=pid).first() if pid else None
        if person is None or not scope.can(request.user, "vehicles.edit", unit=person.org_unit):
            raise field_error("personnel", "out_of_scope", "That person is outside your scope.")
        if person.status in NOT_SERVING:
            raise field_error("personnel", "not_serving", "This person has left the service.")
        cat = VehicleCategory.objects.filter(pk=cid).first() if cid else None
        if cat is None:
            raise field_error("category", "invalid", "Choose a vehicle category.")
        issued, expires = _day(d, "issued_on"), _day(d, "expires_on")
        if issued and expires and expires < issued:
            raise field_error("expires_on", "before_issue", "The expiry cannot be before the issue date.")
        fields = {"licence_ref": str(d.get("licence_ref") or "").strip()[:60], "issued_on": issued, "expires_on": expires,
                  "note": str(d.get("note") or "").strip()[:300]}
        try:
            with transaction.atomic():
                live = DriverAuthorisation.objects.select_for_update().filter(personnel=person, category=cat, revoked_at__isnull=True).first()
                if live:
                    for k, v in fields.items():
                        setattr(live, k, v)
                    live.save()
                    created = False
                else:
                    live = DriverAuthorisation.objects.create(personnel=person, category=cat, created_by_username=request.user.username, **fields)
                    created = True
        except IntegrityError:
            raise field_error("category", "duplicate", "This person already has a live authorisation for that category.")
        record("vehicle.driver_authorisation_save", request=request, entity_type="vehicle_driver_authorisation", entity_id=live.pk,
               metadata={"created": created, "category": cat.code, "expires_on": expires.isoformat() if expires else None})
        live = DriverAuthorisation.objects.select_related("personnel", "category").get(pk=live.pk)
        return Response(_out(live, timezone.localdate()), status=201 if created else 200)

    @action(detail=True, methods=["post"])
    def revoke(self, request, pk=None):
        """{reason}: end an authorisation. The row stays (revoked); a new one can be recorded afterwards."""
        a = DriverAuthorisation.objects.filter(pk=_uid(pk), personnel__in=people_in_scope(request.user)).select_related("personnel__org_unit", "category").first()
        if a is None or not scope.can(request.user, "vehicles.edit", unit=a.personnel.org_unit):
            raise field_error("id", "not_found", "That authorisation was not found in your scope.")
        reason = str(json_body(request).get("reason") or "").strip()[:300]
        if not reason:
            raise field_error("reason", "required", "Give a reason.")
        if a.revoked_at is None:
            a.revoked_at, a.revoked_reason = timezone.now(), reason
            a.save(update_fields=["revoked_at", "revoked_reason", "updated_at"])
            record("vehicle.driver_authorisation_revoke", request=request, entity_type="vehicle_driver_authorisation", entity_id=a.pk,
                   metadata={"category": a.category.code})
        return Response(_out(a, timezone.localdate()))
