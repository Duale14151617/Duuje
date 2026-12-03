"""Fuel-against-distance check: gathers the fuel log, GPS positions, trip log and odometer readings for the vehicles the caller may see
and hands them to `fuelcheck.analyse`. Read-only. Needs vehicles.view, narrowed to the caller's unit scope; every read is audited.
Fuel cost is never part of this output (that needs vehicles.cost and has no bearing on the check)."""
from collections import defaultdict
from datetime import timedelta

from django.db.models import Count, Sum
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.errors import field_error
from apps.core.params import uuid_param
from apps.organization.models import OrganizationalUnit

from . import fuelcheck, servicedue, services as svc
from .geo import haversine_km
from .geofences import MIN_STEP_KM
from .models import FuelEntry, MaintenanceRecord, ServiceInterval, Vehicle, VehicleCategory, VehiclePosition, VehicleTrip

MAX_DAYS = 92
DEFAULT_DAYS = 30
MAX_VEHICLES = 1000


def window(params):
    today = timezone.localdate()
    end = svc._date(params.get("to"), "to") if params.get("to") else today
    start = svc._date(params.get("from"), "from") if params.get("from") else end - timedelta(days=DEFAULT_DAYS - 1)
    if start > end or (end - start).days >= MAX_DAYS:
        raise field_error("from", "invalid_range", f"Choose a period of at most {MAX_DAYS} days.")
    return start, end


def _gps_km(vehicle_ids, start, end):
    """Distance along each vehicle's non-void positions in the window (same drift rule as the route trail): {vehicle_id: (km, count)}."""
    km, count, anchor = defaultdict(float), defaultdict(int), {}
    rows = (VehiclePosition.objects.filter(vehicle_id__in=vehicle_ids, voided_at__isnull=True, recorded_at__date__gte=start, recorded_at__date__lte=end)
            .order_by("vehicle_id", "recorded_at", "id").values_list("vehicle_id", "latitude", "longitude").iterator(chunk_size=5000))
    for vid, lat, lon in rows:
        pt = (float(lat), float(lon))
        count[vid] += 1
        if vid not in anchor:
            anchor[vid] = pt
            continue
        step = haversine_km(anchor[vid][0], anchor[vid][1], pt[0], pt[1])
        if step >= MIN_STEP_KM:
            km[vid] += step
            anchor[vid] = pt
    return {vid: (round(km[vid], 2), count[vid]) for vid in count}


def gather(vehicles, start, end):
    """One input row per vehicle for fuelcheck.analyse."""
    ids = [v.pk for v in vehicles]
    fuel = {r["vehicle_id"]: r for r in FuelEntry.objects.filter(vehicle_id__in=ids, voided_at__isnull=True, filled_on__gte=start, filled_on__lte=end)
            .values("vehicle_id").annotate(litres=Sum("litres"), n=Count("id"))}
    readings = defaultdict(list)
    for vid, odo in FuelEntry.objects.filter(vehicle_id__in=ids, voided_at__isnull=True, filled_on__gte=start, filled_on__lte=end).values_list("vehicle_id", "odometer"):
        readings[vid].append(odo)
    trip_km = defaultdict(int)
    for vid, a, b in (VehicleTrip.objects.filter(vehicle_id__in=ids, state="completed", started_at__date__gte=start, started_at__date__lte=end)
                      .values_list("vehicle_id", "start_odometer", "end_odometer")):
        readings[vid].extend(x for x in (a, b) if x is not None)
        if b is not None:
            trip_km[vid] += b - a
    gps = _gps_km(ids, start, end)
    rows = []
    for v in vehicles:
        f = fuel.get(v.pk)
        odo = readings.get(v.pk) or []
        span = (max(odo) - min(odo)) if len(odo) >= 2 else None
        g = gps.get(v.pk)
        rows.append({"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "make": v.make, "model": v.model,
                     "unit": v.org_unit.code if v.org_unit_id else "", "category": v.category.code if v.category_id else "",
                     "category_name": v.category.name_en if v.category_id else "",
                     "litres": float(f["litres"]) if f else 0.0, "fuel_entries": f["n"] if f else 0,
                     "gps_km": g[0] if g else None, "positions": g[1] if g else 0,
                     "trip_km": float(trip_km[v.pk]) if v.pk in trip_km else None, "odo_km": float(span) if span is not None else None})
    return rows


def gather_service(vehicles):
    """One input row per vehicle for servicedue.evaluate: odometer readings (fuel log and completed or open trips), completed service
    records and maintenance records still open."""
    ids = [v.pk for v in vehicles]
    readings = defaultdict(list)
    for vid, day, odo in FuelEntry.objects.filter(vehicle_id__in=ids, voided_at__isnull=True).values_list("vehicle_id", "filled_on", "odometer"):
        readings[vid].append((day, odo))
    for vid, started, ended, a, b in (VehicleTrip.objects.filter(vehicle_id__in=ids).exclude(state="void")
                                      .values_list("vehicle_id", "started_at", "ended_at", "start_odometer", "end_odometer")):
        readings[vid].append((timezone.localtime(started).date(), a))
        if b is not None and ended is not None:
            readings[vid].append((timezone.localtime(ended).date(), b))
    services, opened = defaultdict(list), defaultdict(list)
    for vid, kind, state, day, due in (MaintenanceRecord.objects.filter(vehicle_id__in=ids)
                                       .values_list("vehicle_id", "kind", "state", "performed_on", "next_due_date")):
        if state == "completed" and kind == "service":
            services[vid].append({"date": day, "next_due_date": due})
        elif state == "open":
            opened[vid].append({"kind": kind, "performed_on": day})
    return [{"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "make": v.make, "model": v.model,
             "unit": v.org_unit.code if v.org_unit_id else "", "category_name": v.category.name_en if v.category_id else "",
             "readings": readings.get(v.pk, []), "services": services.get(v.pk, []), "open_records": opened.get(v.pk, [])} for v in vehicles]


def uuid_param_value(value):
    """A UUID from a request body value, or None when it is missing or malformed."""
    import uuid
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        return None


def service_due_result(user, unit_id, params, explicit=()):
    """The service-due analysis for the vehicles `user` may see (optionally under one unit). Shared by the page and the weekly digest.
    Stored category rules apply except for intervals typed in `explicit`."""
    q = scope.unit_scope_q(user, "vehicles.view", "org_unit__")
    if q is None:
        return servicedue.evaluate([], timezone.localdate(), params)
    qs = Vehicle.objects.filter(q).exclude(status="decommissioned").select_related("org_unit", "category")
    if unit_id:
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first()
        qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
    vehicles = list(qs.order_by("vehicle_id")[:MAX_VEHICLES])
    rules = {r.category_id: r for r in ServiceInterval.objects.all()}
    rows = gather_service(vehicles)
    typed = bool(set(explicit) & {"every_km", "every_months"})
    for row, v in zip(rows, vehicles):
        r = rules.get(v.category_id)
        if r:
            rule = {k: getattr(r, k) for k in ("every_km", "every_months") if k not in explicit}
            if rule:
                row["rule"] = rule
        row["rule_source"] = "custom" if typed else ("category" if r else "default")
    return servicedue.evaluate(rows, timezone.localdate(), params)


class VehicleInsightViewSet(viewsets.GenericViewSet):
    """Read-only analyses built on the fuel log, trip log and position trail."""

    permission_classes = [ScopedPermission]
    permission_map = {"fuel_check": ("vehicles.view", "any"), "service_due": ("vehicles.view", "any"),
                      "service_rules": ("vehicles.view", "any"), "service_rule_set": ("vehicles.configure", "global")}
    queryset = Vehicle.objects.none()

    @action(detail=False, methods=["get"], url_path="fuel-check")
    def fuel_check(self, request):
        """?from=&to= (at most 92 days, default the last 30) &org_unit=<id> (a unit and everything below it) and optional limits:
        tolerance, high_factor, min_peers, min_litres, min_km, disagree_factor, disagree_min_km, absolute_limit_l100.
        Vehicles with a flag come first. A flag asks a person to look; it does not say anything was done wrong."""
        q = scope.unit_scope_q(request.user, "vehicles.view", "org_unit__")
        start, end = window(request.query_params)
        try:
            params = fuelcheck.clean_params({k: request.query_params.get(k) for k in fuelcheck.DEFAULTS})
        except ValueError as e:
            raise field_error(str(e), "invalid", "That value is outside the allowed range.")
        if q is None:
            return Response({"from": start, "to": end, "params": params, "peers": {}, "vehicles": [], "summary": _summary([])})
        qs = Vehicle.objects.filter(q).exclude(status="decommissioned").select_related("org_unit", "category")
        uid = uuid_param(request, "org_unit")
        if uid:
            unit = OrganizationalUnit.objects.filter(pk=uid).first()
            qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
        vehicles = list(qs.order_by("vehicle_id")[:MAX_VEHICLES])
        result = fuelcheck.analyse(gather(vehicles, start, end), params)
        record_read(request, "vehicle.read_fuel_check", entity_type="vehicle_fuel_check", count=len(result["vehicles"]))
        return Response({"from": start, "to": end, "params": result["params"], "peers": result["peers"], "vehicles": result["vehicles"],
                         "summary": _summary(result["vehicles"]),
                         "note": "A flag is a question for a person to look into. Idling, generators, towing, heavy loads and bad roads all raise "
                                 "consumption, and a vehicle with no GPS or odometer data cannot be judged."})


def _summary(rows):
    return {"vehicles": len(rows), "judged": sum(1 for r in rows if r["judged"]), "flagged": sum(1 for r in rows if r["flags"]),
            "high": sum(1 for r in rows if any(f["level"] == "high" for f in r["flags"])),
            "litres": round(sum(r["litres"] for r in rows), 1), "no_distance_data": sum(1 for r in rows if r["km"] is None and r["litres"] > 0)}

    @action(detail=False, methods=["get"], url_path="service-due")
    def service_due(self, request):
        """Vehicles due or overdue for their regular service, most urgent first. ?org_unit=<id> (a unit and everything below it) and the
        optional intervals every_km, every_months, warn_km, warn_days, open_days. An interval typed here overrides the stored rule for the
        vehicle's category, which overrides the shared default; every row says which one it used. Read-only."""
        raw = {k: request.query_params.get(k) for k in servicedue.DEFAULTS}
        try:
            params = servicedue.clean_params(raw)
        except ValueError as e:
            raise field_error(str(e), "invalid", "That value is outside the allowed range.")
        explicit = {k for k, v in raw.items() if v not in (None, "")}
        result = service_due_result(request.user, uuid_param(request, "org_unit"), params, explicit)
        record_read(request, "vehicle.read_service_due", entity_type="vehicle_service_due", count=len(result["vehicles"]))
        return Response({**result, "note": "The service record holds no odometer, so distance since the last service is estimated from the "
                                           "nearest fuel or trip odometer reading. The intervals are a policy choice."})

    @action(detail=False, methods=["get"], url_path="service-rules")
    def service_rules(self, request):
        """Every active category with its stored interval (0 = none stored) and the shared defaults."""
        rows = {r.category_id: r for r in ServiceInterval.objects.all()}
        cats = VehicleCategory.objects.filter(active=True).order_by("sort_order", "name_en") if hasattr(VehicleCategory, "sort_order") else VehicleCategory.objects.filter(active=True)
        return Response({"defaults": servicedue.DEFAULTS,
                         "categories": [{"id": str(c.pk), "code": c.code, "name_en": c.name_en, "name_so": c.name_so,
                                         "every_km": rows[c.pk].every_km if c.pk in rows else 0,
                                         "every_months": rows[c.pk].every_months if c.pk in rows else 0} for c in cats]})

    @action(detail=False, methods=["post"], url_path="service-rules/set")
    def service_rule_set(self, request):
        """{category, every_km, every_months}: store the interval for one category. 0 and 0 removes the rule. Audited."""
        d = request.data
        cat = VehicleCategory.objects.filter(pk=uuid_param_value(d.get("category"))).first()
        if cat is None:
            raise field_error("category", "invalid", "Choose a vehicle category.")
        out = {}
        for k, hi in (("every_km", 200000), ("every_months", 60)):
            try:
                n = int(d.get(k) or 0)
            except (TypeError, ValueError):
                raise field_error(k, "invalid", "Enter a whole number.")
            if not 0 <= n <= hi:
                raise field_error(k, "invalid", f"Enter a number from 0 to {hi}.")
            out[k] = n
        if out["every_km"] == 0 and out["every_months"] == 0:
            ServiceInterval.objects.filter(category=cat).delete()
        else:
            ServiceInterval.objects.update_or_create(category=cat, defaults={**out, "updated_by_username": request.user.username})
        record("vehicle.service_interval_set", request=request, entity_type="vehicle_category", entity_id=cat.pk, metadata=out)
        return Response({"category": str(cat.pk), **out})
