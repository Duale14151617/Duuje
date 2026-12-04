"""Vehicle incident log: accident, breakdown and damage reports, with a short status flow and repeat counts.

Reading needs vehicles.view (narrowed to the caller's unit scope and the restricted-department gate). Reporting, assessing and closing need
vehicles.edit over the vehicle's unit. The person who reported an incident cannot assess it. Everything is audited. Reports carry a
device-made client_id, so a report sent twice (a dropped connection, a retry) is stored once.
"""
import uuid
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.errors import field_error
from apps.core.params import json_body, uuid_param
from apps.organization import profiles as org_profiles
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from . import incidents as rules
from .models import MaintenanceRecord, Vehicle, VehicleIncident
from .views import _uid

MAX_ROWS = 300
MAX_WINDOW_ROWS = 5000


def _visible(user):
    """Incidents on vehicles the caller may see, with the restricted-department gate applied to the vehicle's unit."""
    q = scope.unit_scope_q(user, "vehicles.view", "vehicle__org_unit__")
    if q is None:
        return VehicleIncident.objects.none()
    return VehicleIncident.objects.filter(q)


def _out(i):
    v, d = i.vehicle, i.driver
    return {"id": str(i.pk), "client_id": str(i.client_id),
            "vehicle": {"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "unit": v.org_unit.code},
            "driver": {"id": str(d.pk), "full_name": d.full_name, "service_number": d.service_number or ""} if d else None,
            "occurred_at": i.occurred_at.isoformat(), "kind": i.kind, "severity": i.severity, "description": i.description,
            "location": i.location, "injuries": i.injuries, "status": i.status,
            "maintenance": str(i.maintenance_id) if i.maintenance_id else None,
            "reported_by": i.reported_by_username, "assessed_by": i.assessed_by_username, "assessed_note": i.assessed_note,
            "assessed_at": i.assessed_at.isoformat() if i.assessed_at else None,
            "closed_by": i.closed_by_username, "closed_note": i.closed_note,
            "closed_at": i.closed_at.isoformat() if i.closed_at else None}


def _load(pk):
    return VehicleIncident.objects.select_related("vehicle__org_unit", "driver")


def incident_summary(user, unit=None):
    """Counts for the morning page and the digest: open and serious-open incidents among those `user` may see (optionally under one unit)."""
    qs = _visible(user).exclude(status="closed")
    if unit is not None:
        qs = qs.filter(vehicle__org_unit__path__startswith=unit.path)
    rows = list(qs.values("status", "severity")[:MAX_WINDOW_ROWS])
    return rules.summarise(rows)


class IncidentViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    permission_map = {"list": ("vehicles.view", "any"), "overview": ("vehicles.view", "any"),
                      "report": ("vehicles.edit", "any"), "assess": ("vehicles.edit", "any"), "close": ("vehicles.edit", "any")}
    queryset = VehicleIncident.objects.none()

    def list(self, request):
        """?vehicle=<id> &status= &kind= &driver=<id>. Newest first; capped at 300 rows."""
        qs = _visible(request.user).select_related("vehicle__org_unit", "driver")
        veh, drv = uuid_param(request, "vehicle"), uuid_param(request, "driver")
        if veh:
            qs = qs.filter(vehicle_id=veh)
        if drv:
            qs = qs.filter(driver_id=drv)
        for f in ("status", "kind"):
            val = request.query_params.get(f)
            if val:
                qs = qs.filter(**{f: val})
        rows = [_out(i) for i in qs[:MAX_ROWS]]
        record_read(request, "vehicle.read_incidents", entity_type="vehicle_incident", count=len(rows))
        return Response({"results": rows, "limited": len(rows) >= MAX_ROWS})

    @action(detail=False, methods=["get"])
    def overview(self, request):
        """Counts by status and the vehicles and drivers with repeat incidents inside the window (default 180 days, at least 2)."""
        try:
            days = max(30, min(730, int(request.query_params.get("days") or rules.REPEAT_DAYS)))
        except ValueError:
            days = rules.REPEAT_DAYS
        today = timezone.localdate()
        base = _visible(request.user)
        counts = rules.summarise(list(base.values("status", "severity")[:MAX_WINDOW_ROWS]))
        win = list(base.filter(occurred_at__gte=timezone.now() - timedelta(days=days))
                   .select_related("vehicle", "driver").values("vehicle_id", "driver_id", "occurred_at",
                                                                 "vehicle__vehicle_id", "vehicle__plate", "driver__full_name")[:MAX_WINDOW_ROWS])
        rows = [{"vehicle": str(w["vehicle_id"]), "driver": str(w["driver_id"]) if w["driver_id"] else None,
                 "occurred_on": timezone.localtime(w["occurred_at"]).date()} for w in win]
        rep = rules.repeats(rows, today, days)
        vnames = {str(w["vehicle_id"]): {"vehicle_id": w["vehicle__vehicle_id"], "plate": w["vehicle__plate"]} for w in win}
        dnames = {str(w["driver_id"]): w["driver__full_name"] for w in win if w["driver_id"]}
        for r in rep["vehicles"]:
            r.update(vnames.get(r["id"], {}))
        for r in rep["drivers"]:
            r["full_name"] = dnames.get(r["id"], "")
        record_read(request, "vehicle.read_incident_overview", entity_type="vehicle_incident", count=len(win))
        return Response({"counts": counts, "repeats": rep,
                         "note": "A repeat count is a prompt to look at the vehicle or the circumstances. It is not a finding about a person."})

    @action(detail=False, methods=["post"])
    def report(self, request):
        """{client_id, vehicle, occurred_at, kind, severity, description, location?, injuries?, driver?}. Sending the same client_id again returns the stored report."""
        d = json_body(request)
        try:
            cid = uuid.UUID(str(d.get("client_id")))
        except (ValueError, AttributeError):
            raise field_error("client_id", "invalid", "A report needs an identifier made by the device.")
        existing = _load(None).filter(client_id=cid).first()
        if existing is not None:
            if existing.reported_by_username != request.user.username or not _visible(request.user).filter(pk=existing.pk).exists():
                raise field_error("client_id", "duplicate", "That identifier is already used.")
            return Response(_out(existing), status=200)
        vid = _uid(d.get("vehicle"))
        vq = scope.unit_scope_q(request.user, "vehicles.view", "org_unit__")
        veh = Vehicle.objects.select_related("org_unit").filter(vq, pk=vid).first() if (vid and vq is not None) else None
        if veh is None or not scope.can(request.user, "vehicles.edit", unit=veh.org_unit):
            raise field_error("vehicle", "out_of_scope", "That vehicle is outside your scope.")
        kind, sev = str(d.get("kind") or ""), str(d.get("severity") or "")
        if kind not in rules.KINDS:
            raise field_error("kind", "invalid", "Choose accident, breakdown, damage or other.")
        if sev not in rules.SEVERITIES:
            raise field_error("severity", "invalid", "Choose minor, moderate or serious.")
        desc = str(d.get("description") or "").strip()[:1000]
        if not desc:
            raise field_error("description", "required", "Say what happened.")
        when = parse_datetime(str(d.get("occurred_at") or ""))
        if when is None:
            raise field_error("occurred_at", "invalid", "Enter the date and time it happened.")
        if timezone.is_naive(when):
            when = timezone.make_aware(when)
        if when > timezone.now() + timedelta(minutes=10):
            raise field_error("occurred_at", "future", "That time is in the future.")
        driver = None
        if d.get("driver"):
            pid = _uid(d.get("driver"))
            q = scope.unit_scope_q(request.user, "vehicles.view", "org_unit__")
            driver = org_profiles.apply_roster_gate(request.user, Personnel.objects.filter(q, pk=pid)).first() if (pid and q is not None) else None
            if driver is None:
                raise field_error("driver", "out_of_scope", "That person is outside your scope.")
            if driver.status in NOT_SERVING:
                raise field_error("driver", "not_serving", "This person has left the service.")
        try:
            with transaction.atomic():
                inc = VehicleIncident.objects.create(
                    client_id=cid, vehicle=veh, driver=driver, occurred_at=when, kind=kind, severity=sev, description=desc,
                    location=str(d.get("location") or "").strip()[:200], injuries=bool(d.get("injuries")),
                    reported_by_username=request.user.username)
        except IntegrityError:  # the same report arrived twice at once: the first one stands
            inc = VehicleIncident.objects.filter(client_id=cid, reported_by_username=request.user.username).first()
            if inc is None:
                raise field_error("client_id", "duplicate", "That identifier is already used.")
            return Response(_out(_load(None).get(pk=inc.pk)), status=200)
        record("vehicle.incident_report", request=request, entity_type="vehicle_incident", entity_id=inc.pk,
               metadata={"vehicle": veh.vehicle_id, "kind": kind, "severity": sev, "injuries": inc.injuries})
        return Response(_out(_load(None).get(pk=inc.pk)), status=201)

    def _step(self, request, pk, target):
        inc = _load(None).filter(pk=_uid(pk)).first()
        if inc is None or not _visible(request.user).filter(pk=inc.pk).exists() or not scope.can(request.user, "vehicles.edit", unit=inc.vehicle.org_unit):
            raise field_error("id", "not_found", "That incident was not found in your scope.")
        return inc

    @action(detail=True, methods=["post"])
    def assess(self, request, pk=None):
        """{note, maintenance?}: record the assessment. Someone other than the reporter. `maintenance` links a maintenance record of the same vehicle."""
        d = json_body(request)
        inc = self._step(request, pk, "assessed")
        with transaction.atomic():
            inc = VehicleIncident.objects.select_for_update().get(pk=inc.pk)
            if not rules.can_move(inc.status, "assessed"):
                raise field_error("status", "invalid_move", "This incident is already %s." % inc.status)
            if not rules.may_assess(inc.reported_by_username, request.user.username):
                raise field_error("id", "same_person", "Someone other than the reporter must assess this incident.")
            note = str(d.get("note") or "").strip()[:1000]
            if not note:
                raise field_error("note", "required", "Write the assessment.")
            m = None
            if d.get("maintenance"):
                m = MaintenanceRecord.objects.filter(pk=_uid(d.get("maintenance")), vehicle_id=inc.vehicle_id).first() if _uid(d.get("maintenance")) else None
                if m is None:
                    raise field_error("maintenance", "invalid", "Choose a maintenance record of this vehicle.")
            inc.status, inc.assessed_note, inc.assessed_by_username, inc.assessed_at = "assessed", note, request.user.username, timezone.now()
            inc.maintenance = m
            inc.save()
        record("vehicle.incident_assess", request=request, entity_type="vehicle_incident", entity_id=inc.pk,
               metadata={"vehicle": inc.vehicle.vehicle_id, "linked_maintenance": bool(m)})
        return Response(_out(_load(None).get(pk=inc.pk)))

    @action(detail=True, methods=["post"])
    def close(self, request, pk=None):
        """{note}: close the incident. Closing a report that was never assessed needs someone other than the reporter."""
        d = json_body(request)
        inc = self._step(request, pk, "closed")
        with transaction.atomic():
            inc = VehicleIncident.objects.select_for_update().get(pk=inc.pk)
            if not rules.can_move(inc.status, "closed"):
                raise field_error("status", "invalid_move", "This incident is already closed.")
            if inc.status == "reported" and not rules.may_assess(inc.reported_by_username, request.user.username):
                raise field_error("id", "same_person", "Someone other than the reporter must assess or close this incident.")
            note = str(d.get("note") or "").strip()[:1000]
            if not note:
                raise field_error("note", "required", "Say why it is closed.")
            inc.status, inc.closed_note, inc.closed_by_username, inc.closed_at = "closed", note, request.user.username, timezone.now()
            inc.save()
        record("vehicle.incident_close", request=request, entity_type="vehicle_incident", entity_id=inc.pk,
               metadata={"vehicle": inc.vehicle.vehicle_id})
        return Response(_out(_load(None).get(pk=inc.pk)))
