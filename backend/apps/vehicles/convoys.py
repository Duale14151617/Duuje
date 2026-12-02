"""Convoy mode: group vehicles into a convoy and be told when one falls behind, stays stopped while the others move, or stops reporting.

The rules are in convoy_logic.py. This module reads the position reports that already exist, keeps one open alert per problem (opened when
the condition starts, closed when it clears), and sends the email alert (kind "convoy") when one opens. It is checked in two ways:
  * whenever a position arrives for a vehicle in an active convoy (a straggler or a stop shows up at once), and
  * on a timer (`check_convoys`, or the outside scheduler through schedules/run-due/), which is what notices a vehicle that has gone silent.
Nothing here changes a vehicle, a trip or a position. A failure while checking is logged and never blocks the position report.
"""
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.concurrency import VersionConflict, require_version
from apps.core.errors import field_error
from apps.core.params import json_body
from apps.organization.models import OrganizationalUnit

from . import convoy_logic as cl
from .models import Convoy, ConvoyAlert, ConvoyMember, Vehicle, VehiclePosition
from .views import _Page, _uid

log = logging.getLogger("armyhq.convoys")
MAX_MEMBERS = 40
FIX_WINDOW_MIN = 180  # how far back positions are read to judge a stop


# ---- reading the situation ------------------------------------------------------------------------------------------------------
def _fixes(vehicle_id, now, window_min):
    rows = list(VehiclePosition.objects.filter(vehicle_id=vehicle_id, voided_at__isnull=True, recorded_at__lte=now + timedelta(minutes=5),
                                               recorded_at__gte=now - timedelta(minutes=window_min)).order_by("recorded_at").values_list("latitude", "longitude", "recorded_at"))
    if not rows:  # nothing recent: the newest ever position is still needed to say how long the vehicle has been silent
        last = (VehiclePosition.objects.filter(vehicle_id=vehicle_id, voided_at__isnull=True, recorded_at__lte=now + timedelta(minutes=5))
                .order_by("-recorded_at").values_list("latitude", "longitude", "recorded_at").first())
        rows = [last] if last else []
    return [(float(a), float(b), at) for a, b, at in rows]


def assess(convoy, now=None):
    """Live reading of a convoy: per member, its newest position and which conditions hold. Writes nothing."""
    now = now or timezone.now()
    members = list(convoy.members.filter(left_at__isnull=True).select_related("vehicle").order_by("order", "joined_at"))
    window = min(max(convoy.max_stop_minutes * 2, 60), FIX_WINDOW_MIN)
    fixes = {m.vehicle_id: _fixes(m.vehicle_id, now, window) for m in members}
    lead = convoy.lead_vehicle_id or (members[0].vehicle_id if members else None)
    res = cl.evaluate(fixes, lead, now, float(convoy.max_gap_km), convoy.max_stop_minutes, convoy.max_silence_minutes)
    return members, fixes, lead, res


def _member_out(m, fixes, lead, res, now):
    v, f, r = m.vehicle, fixes.get(m.vehicle_id) or [], res.get(m.vehicle_id, {})
    last = f[-1] if f else None
    return {"vehicle": {"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "make": v.make, "model": v.model}, "order": m.order,
            "is_lead": m.vehicle_id == lead,
            "last": None if last is None else {"latitude": f"{last[0]:.6f}", "longitude": f"{last[1]:.6f}", "at": last[2],
                                              "age_minutes": max(int((now - last[2]).total_seconds() // 60), 0)},
            "never_reported": last is None, "silent_minutes": r.get("silent"), "straggler_km": r.get("straggler"), "stopped_minutes": r.get("stopped")}


def _convoy_out(c, detail=False, now=None):
    now = now or timezone.now()
    open_alerts = list(c.alerts.filter(closed_at__isnull=True).select_related("vehicle").order_by("opened_at"))
    d = {"id": str(c.pk), "name": c.name, "state": c.state, "org_unit": {"id": str(c.org_unit_id), "code": c.org_unit.code, "name_en": c.org_unit.name_en, "name_so": c.org_unit.name_so},
         "lead_vehicle": str(c.lead_vehicle_id) if c.lead_vehicle_id else None, "max_gap_km": str(c.max_gap_km), "max_stop_minutes": c.max_stop_minutes,
         "max_silence_minutes": c.max_silence_minutes, "note": c.note, "started_at": c.started_at, "ended_at": c.ended_at, "version": c.version,
         "members": c.members.filter(left_at__isnull=True).count(),
         "open_alerts": [_alert_out(a) for a in open_alerts]}
    if detail:
        if c.state == "active":
            members, fixes, lead, res = assess(c, now)
            d["situation"] = res.get("_convoy")
            d["member_status"] = [_member_out(m, fixes, lead, res, now) for m in members]
        else:
            ms = list(c.members.filter(left_at__isnull=True).select_related("vehicle").order_by("order", "joined_at"))
            d["situation"] = None
            d["member_status"] = [{"vehicle": {"id": str(m.vehicle_id), "vehicle_id": m.vehicle.vehicle_id, "plate": m.vehicle.plate, "make": m.vehicle.make,
                                               "model": m.vehicle.model}, "order": m.order, "is_lead": m.vehicle_id == c.lead_vehicle_id, "last": None,
                                   "never_reported": False, "silent_minutes": None, "straggler_km": None, "stopped_minutes": None} for m in ms]
        d["recent_alerts"] = [_alert_out(a) for a in c.alerts.select_related("vehicle").order_by("-opened_at")[:50]]
    return d


def _alert_out(a):
    v = a.vehicle
    return {"id": str(a.pk), "kind": a.kind, "vehicle": {"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate}, "opened_at": a.opened_at,
            "closed_at": a.closed_at, "close_reason": a.close_reason, "detail": a.detail}


# ---- keeping alerts in step ------------------------------------------------------------------------------------------------------
def _open(convoy, vehicle, kind, detail, now):
    try:
        with transaction.atomic():
            a = ConvoyAlert.objects.create(convoy=convoy, vehicle=vehicle, kind=kind, opened_at=now, detail=detail)
    except IntegrityError:
        return None  # already open
    from apps.schedules import alerts
    alerts.convoy_alert(convoy, vehicle, kind, detail, a.pk)
    return a


def reconcile(convoy, now=None):
    """Open an alert for each condition that has started and close the ones that have cleared. Returns how many were opened."""
    now = now or timezone.now()
    if convoy.state != "active":
        return 0
    members, _fixes_, _lead, res = assess(convoy, now)
    opened = 0
    open_alerts = {(a.vehicle_id, a.kind): a for a in ConvoyAlert.objects.filter(convoy=convoy, closed_at__isnull=True)}
    for m in members:
        r = res[m.vehicle_id]
        silent = r["silent"] is not None
        want = {"silent": ({"minutes": r["silent"]} if silent else None),
                # silence overrides the other two: nothing can be said about where a vehicle is when it is not reporting
                "straggler": (None if silent or r["straggler"] is None else {"gap_km": r["straggler"]}),
                "stopped": (None if silent or r["stopped"] is None else {"minutes": r["stopped"]})}
        for kind, detail in want.items():
            current = open_alerts.pop((m.vehicle_id, kind), None)
            if detail is not None and current is None:
                if _open(convoy, m.vehicle, kind, detail, now):
                    opened += 1
            elif detail is None and current is not None:
                ConvoyAlert.objects.filter(pk=current.pk, closed_at__isnull=True).update(closed_at=now, close_reason="cleared")
    for (_vid, _kind), a in open_alerts.items():  # alerts of vehicles no longer members
        ConvoyAlert.objects.filter(pk=a.pk, closed_at__isnull=True).update(closed_at=now, close_reason="left")
    return opened


def on_position(position):
    """Call after a position was saved: re-check the active convoy the vehicle belongs to. Never raises."""
    try:
        m = ConvoyMember.objects.filter(vehicle_id=position.vehicle_id, left_at__isnull=True, convoy__state="active").select_related("convoy__org_unit").first()
        if m is not None:
            with transaction.atomic():
                reconcile(m.convoy)
    except Exception:
        log.exception("convoy check failed; the position was still saved")


def check_all():
    """Check every active convoy (the timer). Returns {"convoys": n, "alerts_opened": n}."""
    n = opened = 0
    for c in Convoy.objects.filter(state="active").select_related("org_unit"):
        try:
            with transaction.atomic():
                opened += reconcile(c)
            n += 1
        except Exception:
            log.exception("convoy %s could not be checked", c.pk)
    return {"convoys": n, "alerts_opened": opened}


# ---- validation --------------------------------------------------------------------------------------------------------------------
def _num(d, name, default, lo, hi, integer=False):
    v = d.get(name)
    if v in (None, ""):
        return default
    try:
        n = Decimal(str(v))
    except InvalidOperation:
        raise field_error(name, "invalid", "Enter a number.")
    if not (lo <= n <= hi) or (integer and n != n.to_integral_value()):
        raise field_error(name, "invalid", f"Enter a {'whole ' if integer else ''}number from {lo} to {hi}.")
    return int(n) if integer else n.quantize(Decimal("0.01"))


class ConvoyViewSet(viewsets.GenericViewSet):
    """Convoys in the caller's unit scope. Reading needs vehicles.view; creating and managing needs vehicles.edit over the convoy's unit
    and over each vehicle added. Out-of-scope convoys answer 404."""

    permission_classes = [ScopedPermission]
    pagination_class = _Page
    parser_classes = [JSONParser]
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"list": ("vehicles.view", "any"), "retrieve": ("vehicles.view", "any"), "create": ("vehicles.edit", "any"),
                      "update_settings": ("vehicles.edit", "any"), "start": ("vehicles.edit", "any"), "end": ("vehicles.edit", "any"),
                      "add_vehicle": ("vehicles.edit", "any"), "remove_vehicle": ("vehicles.edit", "any")}
    queryset = Convoy.objects.none()

    def _scoped(self):
        q = scope.unit_scope_q(self.request.user, "vehicles.view", "org_unit__")
        return Convoy.objects.none() if q is None else Convoy.objects.filter(q).select_related("org_unit")

    def _get(self, pk, write=False, lock=False):
        qs = self._scoped()
        if lock:
            qs = qs.select_for_update(of=("self",))
        c = qs.filter(pk=_uid(pk)).first() if _uid(pk) else None
        if c is None or (write and not scope.can(self.request.user, "vehicles.edit", unit=c.org_unit)):
            raise Http404
        return c

    def _vehicle(self, value):
        v = Vehicle.objects.select_related("org_unit").filter(pk=_uid(value)).first() if _uid(value) else None
        if v is None or not scope.can(self.request.user, "vehicles.edit", unit=v.org_unit):
            raise field_error("vehicle", "unknown", "Unknown vehicle.")
        if v.status == "decommissioned":
            raise field_error("vehicle", "decommissioned", "A decommissioned vehicle cannot join a convoy.")
        return v

    def list(self, request):
        qs = self._scoped()
        state = request.query_params.get("state")
        if state in Convoy.STATES:
            qs = qs.filter(state=state)
        page = self.paginate_queryset(qs.order_by("-created_at"))
        record_read(request, "vehicle.read_convoys", entity_type="vehicle_convoy", count=len(page))
        return self.get_paginated_response([_convoy_out(c) for c in page])

    def retrieve(self, request, pk=None):
        c = self._get(pk)
        record_read(request, "vehicle.read_convoy", entity_type="vehicle_convoy", entity_id=c.pk, count=1)
        return Response(_convoy_out(c, detail=True))

    @transaction.atomic
    def create(self, request):
        """{name, org_unit, vehicles: [id, ...], lead_vehicle?, max_gap_km?, max_stop_minutes?, max_silence_minutes?, note?}. Starts as planned."""
        d = json_body(request)
        name = str(d.get("name") or "").strip()[:100]
        if not name:
            raise field_error("name", "required", "Give the convoy a name.")
        uid = _uid(d.get("org_unit"))
        unit = OrganizationalUnit.objects.filter(pk=uid).first() if uid else None
        if unit is None or not scope.can(request.user, "vehicles.edit", unit=unit):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        ids = d.get("vehicles") or []
        if not isinstance(ids, list) or len(ids) > MAX_MEMBERS or len(set(map(str, ids))) != len(ids):
            raise field_error("vehicles", "invalid", f"Send a list of up to {MAX_MEMBERS} different vehicles.")
        vehicles = [self._vehicle(i) for i in ids]
        lead = None
        if d.get("lead_vehicle"):
            lead = next((v for v in vehicles if str(v.pk) == str(d["lead_vehicle"])), None)
            if lead is None:
                raise field_error("lead_vehicle", "invalid", "The lead must be one of the convoy's vehicles.")
        c = Convoy.objects.create(name=name, org_unit=unit, lead_vehicle=lead, max_gap_km=_num(d, "max_gap_km", Decimal("3"), Decimal("0.1"), Decimal("100")),
                                  max_stop_minutes=_num(d, "max_stop_minutes", 15, 2, 240, True), max_silence_minutes=_num(d, "max_silence_minutes", 20, 5, 720, True),
                                  note=str(d.get("note") or "").strip()[:300], created_by_username=request.user.username)
        for i, v in enumerate(vehicles):
            self._join(c, v, i)
        record("vehicle.convoy_create", request=request, entity_type="vehicle_convoy", entity_id=c.pk, metadata={"members": len(vehicles)})
        return Response(_convoy_out(Convoy.objects.select_related("org_unit").get(pk=c.pk), detail=True), status=201)

    def _join(self, convoy, vehicle, order):
        if ConvoyMember.objects.filter(vehicle=vehicle, left_at__isnull=True).exclude(convoy=convoy).exists():
            raise field_error("vehicles", "in_convoy", f"{vehicle.vehicle_id} is already in another convoy.")
        try:
            with transaction.atomic():
                return ConvoyMember.objects.create(convoy=convoy, vehicle=vehicle, order=order)
        except IntegrityError:
            raise field_error("vehicles", "in_convoy", f"{vehicle.vehicle_id} is already in a convoy.")

    @action(detail=True, methods=["post"], url_path="settings")
    @transaction.atomic
    def update_settings(self, request, pk=None):
        """{version, name?, lead_vehicle?, max_gap_km?, max_stop_minutes?, max_silence_minutes?, note?}"""
        d = json_body(request)
        c = self._get(pk, write=True, lock=True)
        if c.version != require_version(d):
            raise VersionConflict()
        if c.state == "ended":
            raise field_error("state", "ended", "An ended convoy cannot be changed.")
        if "name" in d:
            c.name = str(d.get("name") or "").strip()[:100] or c.name
        if "max_gap_km" in d:
            c.max_gap_km = _num(d, "max_gap_km", c.max_gap_km, Decimal("0.1"), Decimal("100"))
        if "max_stop_minutes" in d:
            c.max_stop_minutes = _num(d, "max_stop_minutes", c.max_stop_minutes, 2, 240, True)
        if "max_silence_minutes" in d:
            c.max_silence_minutes = _num(d, "max_silence_minutes", c.max_silence_minutes, 5, 720, True)
        if "note" in d:
            c.note = str(d.get("note") or "").strip()[:300]
        if "lead_vehicle" in d:
            if d["lead_vehicle"] in (None, ""):
                c.lead_vehicle = None
            else:
                m = c.members.filter(left_at__isnull=True, vehicle_id=_uid(d["lead_vehicle"])).first()
                if m is None:
                    raise field_error("lead_vehicle", "invalid", "The lead must be a vehicle in the convoy.")
                c.lead_vehicle_id = m.vehicle_id
        c.version += 1
        c.save()
        record("vehicle.convoy_update", request=request, entity_type="vehicle_convoy", entity_id=c.pk)
        return Response(_convoy_out(c, detail=True))

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def start(self, request, pk=None):
        c = self._get(pk, write=True, lock=True)
        if c.state != "planned":
            raise field_error("state", "not_planned", "Only a planned convoy can be started.")
        if c.members.filter(left_at__isnull=True).count() < 2:
            raise field_error("vehicles", "too_few", "A convoy needs at least two vehicles.")
        c.state, c.started_at, c.version = "active", timezone.now(), c.version + 1
        c.save()
        record("vehicle.convoy_start", request=request, entity_type="vehicle_convoy", entity_id=c.pk)
        return Response(_convoy_out(c, detail=True))

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def end(self, request, pk=None):
        c = self._get(pk, write=True, lock=True)
        if c.state == "ended":
            raise field_error("state", "ended", "This convoy has already ended.")
        now = timezone.now()
        c.state, c.ended_at, c.version = "ended", now, c.version + 1
        c.save()
        ConvoyAlert.objects.filter(convoy=c, closed_at__isnull=True).update(closed_at=now, close_reason="ended")
        ConvoyMember.objects.filter(convoy=c, left_at__isnull=True).update(left_at=now)
        record("vehicle.convoy_end", request=request, entity_type="vehicle_convoy", entity_id=c.pk)
        return Response(_convoy_out(c, detail=True))

    @action(detail=True, methods=["post"], url_path="vehicles/add")
    @transaction.atomic
    def add_vehicle(self, request, pk=None):
        d = json_body(request)
        c = self._get(pk, write=True, lock=True)
        if c.state == "ended":
            raise field_error("state", "ended", "An ended convoy cannot be changed.")
        v = self._vehicle(d.get("vehicle"))
        if c.members.filter(left_at__isnull=True).count() >= MAX_MEMBERS:
            raise field_error("vehicle", "too_many", f"A convoy can have at most {MAX_MEMBERS} vehicles.")
        if c.members.filter(left_at__isnull=True, vehicle=v).exists():
            raise field_error("vehicle", "already_member", "That vehicle is already in this convoy.")
        last = c.members.order_by("-order").values_list("order", flat=True).first()
        self._join(c, v, (last or 0) + 1)
        record("vehicle.convoy_add_vehicle", request=request, entity_type="vehicle_convoy", entity_id=c.pk, metadata={"vehicle_id": v.vehicle_id})
        return Response(_convoy_out(c, detail=True))

    @action(detail=True, methods=["post"], url_path="vehicles/remove")
    @transaction.atomic
    def remove_vehicle(self, request, pk=None):
        d = json_body(request)
        c = self._get(pk, write=True, lock=True)
        m = c.members.filter(left_at__isnull=True, vehicle_id=_uid(d.get("vehicle"))).select_related("vehicle").first() if _uid(d.get("vehicle")) else None
        if m is None:
            raise field_error("vehicle", "unknown", "That vehicle is not in this convoy.")
        now = timezone.now()
        ConvoyMember.objects.filter(pk=m.pk).update(left_at=now)
        ConvoyAlert.objects.filter(convoy=c, vehicle_id=m.vehicle_id, closed_at__isnull=True).update(closed_at=now, close_reason="left")
        if c.lead_vehicle_id == m.vehicle_id:
            c.lead_vehicle = None
            c.save(update_fields=["lead_vehicle", "updated_at"])
        record("vehicle.convoy_remove_vehicle", request=request, entity_type="vehicle_convoy", entity_id=c.pk, metadata={"vehicle_id": m.vehicle.vehicle_id})
        return Response(_convoy_out(c, detail=True))
