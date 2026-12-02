"""Wadi and flood warnings for vehicles: the rainy-season setting, watercourse lines, the warning made when a vehicle is reported near
one, and a check of a planned route.

How a warning is decided (the geometry is in wadi_logic.py):
  * Flood warnings are live only while the season is on (SeasonSetting: calendar months, or switched on / off by headquarters).
  * Each new, usable position is compared with the active watercourse lines whose bounding box could contain it. "Near" means within the
    line's warning distance (default 200 m). A fix less accurate than that distance says nothing reliable and is skipped.
  * A warning is made when a vehicle changes from clear to near, not at every position while it stays near. A fix older than the newest
    one already used is ignored.
  * The warning is stored (WadiAlert) and goes out as an email alert to people who switched "wadi" alerts on. It never stops or alters a
    position report: any failure here is logged and the report is saved anyway.
"""
import logging
from datetime import timedelta

from django.db import transaction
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

from . import geo, wadi_logic as wl
from .models import SeasonSetting, VehicleWadiStatus, WadiAlert, Watercourse
from .views import _Page, _uid

log = logging.getLogger("armyhq.wadis")
MAX_LINES = 3000
MAX_ROUTE_POINTS = 300
MAX_ALERT_DAYS = 90
MAX_LINE_POINTS = 2000
MIN_USABLE_ACCURACY_M = 300  # a fix worse than this is never used for a warning, even near a wide warning distance


# ---- the season --------------------------------------------------------------------------------------------------------------
def season_row():
    row, _ = SeasonSetting.objects.get_or_create(pk=1, defaults={"mode": "auto", "rainy_months": list(wl.DEFAULT_RAINY_MONTHS)})
    return row


def season_active(now=None):
    row = season_row()
    return wl.season_active(row.mode, row.rainy_months, (now or timezone.now()).month), row


def season_out(now=None):
    now = now or timezone.now()
    active, row = season_active(now)
    return {"mode": row.mode, "active": active, "rainy_months": list(row.rainy_months), "note": row.note, "updated_by": row.updated_by_username,
            "updated_at": row.updated_at, "this_month": now.month}


# ---- evaluating a position -----------------------------------------------------------------------------------------------------
def _candidates(lat, lon):
    dlat, dlon = geo.degrees_for_metres(wl.BUFFER_RANGE[1], lat)
    rows = Watercourse.objects.filter(active=True, min_lat__lte=lat + dlat, max_lat__gte=lat - dlat, min_lon__lte=lon + dlon, max_lon__gte=lon - dlon)
    return [{"id": w.pk, "name": w.name, "kind": w.kind, "points": w.points, "buffer_m": w.buffer_m} for w in rows[:500]]


def evaluate_position(position):
    """Call after a position was saved. Never raises."""
    try:
        with transaction.atomic():
            return _evaluate(position)
    except Exception:
        log.exception("wadi check failed; the position was still saved")
        return None


def _evaluate(position):
    if position.voided_at:
        return None
    active, _row = season_active()
    if not active:
        VehicleWadiStatus.objects.filter(vehicle_id=position.vehicle_id, near=True).update(near=False, watercourse=None, distance_m=None)
        return None
    if position.accuracy_m is not None and position.accuracy_m > MIN_USABLE_ACCURACY_M:
        return None
    lat, lon = float(position.latitude), float(position.longitude)
    hit, dist = wl.nearest(lat, lon, _candidates(lat, lon))
    now_near = hit is not None
    status, created = VehicleWadiStatus.objects.select_for_update().get_or_create(
        vehicle_id=position.vehicle_id, defaults={"near": now_near, "watercourse_id": hit["id"] if hit else None,
                                                  "distance_m": round(dist) if hit else None, "as_of": position.recorded_at})
    if created and not now_near:
        return None
    if not created:
        if position.recorded_at <= status.as_of:
            return None
        was_near = status.near
        status.near, status.watercourse_id, status.distance_m, status.as_of = now_near, hit["id"] if hit else None, round(dist) if hit else None, position.recorded_at
        status.save(update_fields=["near", "watercourse", "distance_m", "as_of"])
        if was_near or not now_near:
            return None
    alert = WadiAlert.objects.create(vehicle_id=position.vehicle_id, watercourse_id=hit["id"], occurred_at=position.recorded_at,
                                     latitude=position.latitude, longitude=position.longitude, distance_m=round(dist), position_id=position.pk)
    from apps.schedules import alerts  # email to people who switched this alert on; never raises, sent after commit
    alerts.wadi_alert(alert, position.vehicle, hit["name"], hit["kind"])
    return alert


# ---- serialisers ---------------------------------------------------------------------------------------------------------------
def _line_out(w, thin=True):
    pts = wl.thin(w.points, 120) if thin else w.points
    return {"id": str(w.pk), "name": w.name, "kind": w.kind, "points": pts, "buffer_m": w.buffer_m, "source": w.source, "active": w.active, "version": w.version}


def _alert_out(a):
    v = a.vehicle
    return {"id": str(a.pk), "vehicle": {"id": str(v.pk), "vehicle_id": v.vehicle_id, "plate": v.plate, "make": v.make, "model": v.model},
            "watercourse": {"id": str(a.watercourse_id), "name": a.watercourse.name, "kind": a.watercourse.kind}, "occurred_at": a.occurred_at,
            "latitude": str(a.latitude), "longitude": str(a.longitude), "distance_m": a.distance_m}


def _check_points(value, minimum, name="points"):
    if not isinstance(value, list) or len(value) < minimum or len(value) > MAX_LINE_POINTS:
        raise field_error(name, "invalid", f"Send between {minimum} and {MAX_LINE_POINTS} points as [latitude, longitude] pairs.")
    out = []
    for p in value:
        try:
            lat, lon = float(p[0]), float(p[1])
        except (TypeError, ValueError, IndexError, KeyError):
            raise field_error(name, "invalid", "Each point must be [latitude, longitude].")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise field_error(name, "invalid", "A point is outside the valid range.")
        out.append([round(lat, 6), round(lon, 6)])
    return out


def _buffer(value, default=wl.DEFAULT_BUFFER_M):
    if value in (None, ""):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise field_error("buffer_m", "invalid", "Enter a whole number of metres.")
    if not wl.BUFFER_RANGE[0] <= n <= wl.BUFFER_RANGE[1]:
        raise field_error("buffer_m", "invalid", f"The warning distance must be {wl.BUFFER_RANGE[0]} to {wl.BUFFER_RANGE[1]} metres.")
    return n


def _kind(value):
    k = value or "wadi"
    if k not in Watercourse.KINDS:
        raise field_error("kind", "invalid", "Choose wadi, stream, river or other.")
    return k


def _bbox_fields(points):
    la0, lo0, la1, lo1 = geo.bbox(points)
    return {"min_lat": la0, "min_lon": lo0, "max_lat": la1, "max_lon": lo1}


# ---- API -----------------------------------------------------------------------------------------------------------------------
class WadiViewSet(viewsets.GenericViewSet):
    """Watercourse lines, the rainy-season switch, warnings, and a route check. Reading needs vehicles.view; changing lines or the season
    needs vehicles.configure at headquarters. Warnings are narrowed to the caller's unit scope."""

    permission_classes = [ScopedPermission]
    pagination_class = _Page
    parser_classes = [JSONParser]
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"lines": ("vehicles.view", "any"), "season": ("vehicles.view", "any"), "season_set": ("vehicles.configure", "global"),
                      "status": ("vehicles.view", "any"), "alerts": ("vehicles.view", "any"), "route_check": ("vehicles.view", "any"),
                      "line_add": ("vehicles.configure", "global"), "line_update": ("vehicles.configure", "global")}
    queryset = Watercourse.objects.none()

    @action(detail=False, methods=["get"], url_path="lines")
    def lines(self, request):
        """?bbox=west,south,east,north (optional) &all=1 to include switched-off lines. At most 3000 lines; `truncated` says so."""
        qs = Watercourse.objects.all() if request.query_params.get("all") == "1" else Watercourse.objects.filter(active=True)
        raw = request.query_params.get("bbox")
        if raw:
            try:
                w, s, e, n = (float(x) for x in raw.split(","))
            except ValueError:
                raise field_error("bbox", "invalid", "Use west,south,east,north.")
            qs = qs.filter(max_lat__gte=s, min_lat__lte=n, max_lon__gte=w, min_lon__lte=e)
        rows = list(qs.order_by("name", "created_at")[:MAX_LINES + 1])
        return Response({"lines": [_line_out(x) for x in rows[:MAX_LINES]], "truncated": len(rows) > MAX_LINES, "season": season_out()})

    @action(detail=False, methods=["get"], url_path="season")
    def season(self, request):
        return Response(season_out())

    @action(detail=False, methods=["post"], url_path="season/set")
    def season_set(self, request):
        """{mode: auto|on|off, rainy_months?: [1-12], note?}"""
        d = json_body(request)
        mode = d.get("mode")
        if mode not in ("auto", "on", "off"):
            raise field_error("mode", "invalid", "Choose auto, on or off.")
        try:
            months = wl.clean_months(d["rainy_months"]) if "rainy_months" in d else None
        except (ValueError, TypeError):
            raise field_error("rainy_months", "invalid", "Use month numbers from 1 to 12.")
        if mode == "auto" and months is not None and not months:
            raise field_error("rainy_months", "required", "Choose at least one month for automatic mode.")
        with transaction.atomic():
            row = SeasonSetting.objects.select_for_update().filter(pk=1).first() or season_row()
            before = {"mode": row.mode, "rainy_months": list(row.rainy_months)}
            row.mode = mode
            if months is not None:
                row.rainy_months = months
            row.note = str(d.get("note") or "").strip()[:300]
            row.updated_by_username = request.user.username
            row.save()
            record("vehicle.season_set", request=request, entity_type="vehicle_season", entity_id="1",
                   metadata={"before": before, "after": {"mode": row.mode, "rainy_months": list(row.rainy_months)}})
        return Response(season_out())

    @action(detail=False, methods=["get"], url_path="status")
    def status(self, request):
        """The season, and the vehicles in scope that were last reported near a watercourse while the season is on."""
        q = scope.unit_scope_q(request.user, "vehicles.view", "vehicle__org_unit__")
        season = season_out()
        near = []
        if q is not None and season["active"]:
            rows = (VehicleWadiStatus.objects.filter(q, near=True).select_related("vehicle", "watercourse").order_by("as_of")[:200])
            near = [{"vehicle": {"id": str(s.vehicle_id), "vehicle_id": s.vehicle.vehicle_id, "plate": s.vehicle.plate, "make": s.vehicle.make, "model": s.vehicle.model},
                     "watercourse": {"id": str(s.watercourse_id), "name": s.watercourse.name if s.watercourse_id else "", "kind": s.watercourse.kind if s.watercourse_id else ""},
                     "distance_m": s.distance_m, "as_of": s.as_of} for s in rows]
        record_read(request, "vehicle.read_wadi_status", entity_type="vehicle_wadi_status", count=len(near))
        return Response({"season": season, "lines": Watercourse.objects.filter(active=True).count(), "near": near})

    @action(detail=False, methods=["get"], url_path="alerts")
    def alerts(self, request):
        """Warnings in the last ?days= (1 to 90, default 14), newest first."""
        try:
            days = int(request.query_params.get("days") or 14)
        except ValueError:
            raise field_error("days", "invalid", "Days must be a whole number.")
        if not 1 <= days <= MAX_ALERT_DAYS:
            raise field_error("days", "invalid", f"Days must be between 1 and {MAX_ALERT_DAYS}.")
        q = scope.unit_scope_q(request.user, "vehicles.view", "vehicle__org_unit__")
        qs = WadiAlert.objects.none() if q is None else WadiAlert.objects.filter(q, occurred_at__gte=timezone.now() - timedelta(days=days))
        page = self.paginate_queryset(qs.select_related("vehicle", "watercourse").order_by("-occurred_at"))
        record_read(request, "vehicle.read_wadi_alerts", entity_type="vehicle_wadi_alert", count=len(page))
        return self.get_paginated_response([_alert_out(a) for a in page])

    @action(detail=False, methods=["post"], url_path="route-check")
    def route_check(self, request):
        """{points: [[lat, lon], ...] (2 to 300), buffer_m?}: the watercourses the route crosses or comes near, in the order met along
        the route. Warning distances are each line's own, unless buffer_m widens them. Works whether or not the season is on; the answer
        says which it is."""
        d = json_body(request)
        route = _check_points(d.get("points"), 2, "points")
        if len(route) > MAX_ROUTE_POINTS:
            raise field_error("points", "invalid", f"Send at most {MAX_ROUTE_POINTS} points.")
        extra = 0
        if d.get("buffer_m") not in (None, ""):
            extra = max(0, _buffer(d.get("buffer_m")) - wl.DEFAULT_BUFFER_M)
        la0, lo0, la1, lo1 = geo.bbox(route)
        dlat, dlon = geo.degrees_for_metres(wl.BUFFER_RANGE[1] + extra, (la0 + la1) / 2)
        rows = list(Watercourse.objects.filter(active=True, min_lat__lte=la1 + dlat, max_lat__gte=la0 - dlat, min_lon__lte=lo1 + dlon,
                                               max_lon__gte=lo0 - dlon)[:1500])
        by_id = {str(w.pk): w for w in rows}
        hits = wl.route_hits(route, [{"id": str(w.pk), "points": w.points, "buffer_m": w.buffer_m} for w in rows], extra)
        record_read(request, "vehicle.route_wadi_check", entity_type="vehicle_wadi_route", count=len(hits))
        season = season_out()
        return Response({"season": season, "checked_lines": len(rows), "hits": [{**h, "name": by_id[h["id"]].name, "kind": by_id[h["id"]].kind,
                                                                               "buffer_m": by_id[h["id"]].buffer_m} for h in hits],
                         "note": "Based on mapped lines only. A wadi that is not on the map is not checked, and a dry bed can fill from rain far upstream."})

    @action(detail=False, methods=["post"], url_path="lines/add")
    def line_add(self, request):
        d = json_body(request)
        pts = _check_points(d.get("points"), 2)
        w = Watercourse.objects.create(name=str(d.get("name") or "").strip()[:100], kind=_kind(d.get("kind")), points=pts, buffer_m=_buffer(d.get("buffer_m")),
                                       source="manual", created_by_username=request.user.username, **_bbox_fields(pts))
        record("vehicle.watercourse_add", request=request, entity_type="vehicle_watercourse", entity_id=w.pk, metadata={"points": len(pts)})
        return Response(_line_out(w, thin=False), status=201)

    @action(detail=False, methods=["post"], url_path=r"lines/(?P<wid>[0-9a-f\-]{36})/update")
    def line_update(self, request, wid=None):
        """{version, name?, kind?, buffer_m?, active?, points?}"""
        d = json_body(request)
        with transaction.atomic():
            w = Watercourse.objects.select_for_update().filter(pk=_uid(wid)).first() if _uid(wid) else None
            if w is None:
                raise Http404
            if w.version != require_version(d):
                raise VersionConflict()
            if "name" in d:
                w.name = str(d.get("name") or "").strip()[:100]
            if "kind" in d:
                w.kind = _kind(d.get("kind"))
            if "buffer_m" in d:
                w.buffer_m = _buffer(d.get("buffer_m"))
            if "active" in d:
                w.active = bool(d["active"])
            if "points" in d:
                w.points = _check_points(d["points"], 2)
                for k, v in _bbox_fields(w.points).items():
                    setattr(w, k, v)
            w.version += 1
            w.save()
            record("vehicle.watercourse_update", request=request, entity_type="vehicle_watercourse", entity_id=w.pk, metadata={"active": w.active})
        return Response(_line_out(w, thin=False))
