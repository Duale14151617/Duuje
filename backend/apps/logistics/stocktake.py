"""QR stocktake and QR look-up for assets (weapons and equipment alike: both live in the asset ledger).

  * `asset-qr/labels/` gives the label payloads to print for a unit's store; `asset-qr/resolve/` turns a scanned code (or a typed serial) into the
    asset, so a phone can check an item in or out through the normal weapon issue / return, or asset change, screens.
  * A stocktake counts one unit's store. When it starts, the in-stock assets of that unit (optionally one category) become the expected list.
    Each scan marks one as found, or records something unexpected (belongs elsewhere, is listed as issued, missing or lost, or is a retired item).
    Closing records found / not found / unexpected. Nothing here changes an asset; what to do about a missing item is decided by people.
Visibility and rights are the ledger's own: normal categories need logistics.view / logistics.manage in the unit, restricted ones (weapons) also
logistics.restricted. Every start, scan, close and cancel is audited, and a scan of an asset outside the caller's scope reads as "not found"."""
from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core.concurrency import VersionConflict, require_version
from apps.core.errors import field_error
from apps.core.params import json_body, uuid_param
from apps.organization.models import OrganizationalUnit

from . import assetqr
from . import services as svc
from .models import Asset, InventoryCategory, Stocktake, StocktakeLine

MAX_LABELS = 500
MAX_LIST = 1000


def _secret():
    return settings.SECRET_KEY


def _brief(a):
    return {"id": str(a.pk), "identifier": a.identifier, "description": a.description, "status": a.status,
            "category": {"id": str(a.category_id), "code": a.category.code, "name_en": a.category.name_en, "name_so": a.category.name_so, "restricted": a.category.restricted},
            "org_unit": {"id": str(a.org_unit_id), "code": a.org_unit.code, "name_en": a.org_unit.name_en, "name_so": a.org_unit.name_so},
            "issued_to_unit": None if a.issued_to_unit_id is None else {"id": str(a.issued_to_unit_id), "code": a.issued_to_unit.code}}


def _visible(request):
    return Asset.objects.filter(svc.visible_q(request.user, "org_unit__", "category__")).select_related("category", "org_unit", "issued_to_unit")


class AssetQrViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    permission_map = {"resolve": (("logistics.view", "logistics.restricted"), "any"), "labels": ("logistics.manage", "any")}
    queryset = Asset.objects.none()

    @action(detail=False, methods=["get"])
    def resolve(self, request):
        """?code=<scanned label> or ?identifier=<serial typed by hand> (with ?org_unit= to say whose store it is). Unknown, out-of-scope and
        badly-formed codes all answer 404 alike."""
        qs = _visible(request)
        code, ident = request.query_params.get("code"), (request.query_params.get("identifier") or "").strip()
        asset = None
        if code:
            aid = assetqr.parse(code, _secret())
            asset = qs.filter(pk=aid).first() if aid else None
        elif ident:
            unit = uuid_param(request, "org_unit")
            hits = list(qs.filter(identifier__iexact=ident, **({"org_unit_id": unit} if unit else {}))[:2])
            asset = hits[0] if len(hits) == 1 else None
        if asset is None:
            raise Http404
        out = _brief(asset)
        weapon = getattr(asset, "weapon", None)
        out["kind"] = "weapon" if weapon is not None else "equipment"
        if weapon is not None and scope.can(request.user, "weapons.view", unit=asset.issued_to_unit or asset.org_unit):
            from apps.weapons.models import WeaponCustody
            c = WeaponCustody.objects.filter(asset=asset, returned_at__isnull=True).select_related("personnel").first()
            out["weapon"] = {"weapon_type": weapon.weapon_type, "make_model": weapon.make_model, "caliber": weapon.caliber}
            out["custody"] = None if c is None else {"personnel_name": c.personnel.full_name, "service_number": c.personnel.service_number, "issued_at": c.issued_at}
        record_read(request, "asset.qr_resolve", entity_type="asset", entity_id=asset.pk, count=1)
        return Response(out)

    @action(detail=False, methods=["get"])
    def labels(self, request):
        """?org_unit=<id> (required) &category=<id>: label payloads for the assets of that unit that the caller manages, up to 500, to print."""
        uid = uuid_param(request, "org_unit")
        unit = OrganizationalUnit.objects.filter(pk=uid).first() if uid else None
        if unit is None or not scope.can(request.user, "logistics.manage", unit=unit):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        qs = _visible(request).filter(org_unit=unit).exclude(status="retired")
        cat = uuid_param(request, "category")
        if cat:
            qs = qs.filter(category_id=cat)
        rows = list(qs.order_by("category__code", "identifier")[:MAX_LABELS + 1])
        record_read(request, "asset.qr_labels", entity_type="asset", org_unit=unit, count=min(len(rows), MAX_LABELS))
        return Response({"truncated": len(rows) > MAX_LABELS, "labels": [{"id": str(a.pk), "identifier": a.identifier, "category": a.category.name_en,
                                                                          "payload": assetqr.make(a.pk, _secret())} for a in rows[:MAX_LABELS]]})


class _Page(PageNumberPagination):
    page_size = 25
    max_page_size = 100
    page_size_query_param = "page_size"


def _counts(st):
    lines = st.lines
    return {"expected": st.expected_count, "found": lines.filter(expected=True, scanned_at__isnull=False).count(),
            "unexpected": lines.filter(expected=False).count(), "not_yet_found": lines.filter(expected=True, scanned_at__isnull=True).count()}


def _st_out(st, request=None, lists=False):
    d = {"id": str(st.pk), "name": st.name, "state": st.state,
         "org_unit": {"id": str(st.org_unit_id), "code": st.org_unit.code, "name_en": st.org_unit.name_en, "name_so": st.org_unit.name_so},
         "category": None if st.category_id is None else {"id": str(st.category_id), "name_en": st.category.name_en},
         "started_by": st.started_by_username, "started_at": st.started_at, "closed_by": st.closed_by_username, "closed_at": st.closed_at,
         "close_note": st.close_note, "counts": _counts(st) if st.state == "open" else (st.result.get("counts") or _counts(st)), "version": st.version}
    if lists:
        rows = StocktakeLine.objects.filter(stocktake=st).select_related("asset__category", "asset__org_unit", "asset__issued_to_unit")
        d["not_found"] = [_brief(x.asset) for x in rows.filter(expected=True, scanned_at__isnull=True).order_by("asset__identifier")[:MAX_LIST]]
        d["unexpected"] = [{**_brief(x.asset), "scanned_at": x.scanned_at, "status_at_scan": x.status_at_scan} for x in rows.filter(expected=False).order_by("scanned_at")[:MAX_LIST]]
    return d


class StocktakeViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    pagination_class = _Page
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"list": (("logistics.view", "logistics.restricted"), "any"), "retrieve": (("logistics.view", "logistics.restricted"), "any"),
                      "create": ("logistics.manage", "any"), "scan": ("logistics.manage", "any"), "close": ("logistics.manage", "any"),
                      "cancel": ("logistics.manage", "any")}
    queryset = Stocktake.objects.none()

    def _scoped(self):
        q = scope.unit_scope_q(self.request.user, "logistics.view", "org_unit__")
        r = scope.unit_scope_q(self.request.user, "logistics.restricted", "org_unit__")
        if q is None and r is None:
            return Stocktake.objects.none()
        return Stocktake.objects.filter((q if q is not None else r) | (r if r is not None else q)).select_related("org_unit", "category")

    def _get(self, pk, lock=False, write=False):
        qs = self._scoped()
        if lock:
            qs = qs.select_for_update(of=("self",))
        st = qs.filter(pk=pk).first()
        if st is None or (write and not scope.can(self.request.user, "logistics.manage", unit=st.org_unit)):
            raise Http404
        return st

    def list(self, request):
        qs = self._scoped()
        if request.query_params.get("state") in ("open", "closed", "cancelled"):
            qs = qs.filter(state=request.query_params["state"])
        page = self.paginate_queryset(qs.order_by("-started_at"))
        record_read(request, "stocktake.read_list", entity_type="stocktake", count=len(page))
        return self.get_paginated_response([_st_out(s) for s in page])

    def retrieve(self, request, pk=None):
        st = self._get(pk)
        record_read(request, "stocktake.read", entity_type="stocktake", entity_id=st.pk, count=1)
        return Response(_st_out(st, lists=True))

    @transaction.atomic
    def create(self, request):
        """{org_unit, name?, category?}: starts a count of that unit's in-stock assets (those the caller may handle)."""
        d = json_body(request)
        uid = d.get("org_unit")
        unit = OrganizationalUnit.objects.filter(pk=uid).first() if uid and svc_uuid(uid) else None
        if unit is None or not scope.can(request.user, "logistics.manage", unit=unit):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        cat = None
        if d.get("category"):
            cat = InventoryCategory.objects.filter(pk=d["category"]).first() if svc_uuid(d["category"]) else None
            if cat is None:
                raise field_error("category", "unknown", "Unknown category.")
            svc.authorize(request, unit, cat)
        if Stocktake.objects.filter(org_unit=unit, state="open", category=cat).exists():
            raise field_error("org_unit", "already_open", "A count of this store is already open. Close or cancel it first.")
        qs = _visible(request).filter(org_unit=unit, status="in_stock")
        if cat is not None:
            qs = qs.filter(category=cat)
        assets = list(qs.values_list("pk", flat=True)[:20001])
        if len(assets) > 20000:
            raise field_error("org_unit", "too_many", "More than 20,000 items: count by category.")
        st = Stocktake.objects.create(org_unit=unit, category=cat, name=str(d.get("name") or "").strip()[:100] or f"Stocktake {timezone.localdate().isoformat()}",
                                      expected_count=len(assets), started_by_username=request.user.username)
        StocktakeLine.objects.bulk_create([StocktakeLine(stocktake=st, asset_id=a, expected=True) for a in assets], batch_size=1000)
        record("stocktake.start", request=request, entity_type="stocktake", entity_id=st.pk, metadata={"expected": len(assets)})
        return Response(_st_out(self._get(st.pk)), status=201)

    @action(detail=True, methods=["post"])
    def scan(self, request, pk=None):
        """{code} for a scanned label, or {identifier} typed by hand. Answers what the scan was: found, already_scanned, unexpected, not_found."""
        d = json_body(request)
        with transaction.atomic():
            st = self._get(pk, lock=True, write=True)
            if st.state != "open":
                raise field_error("state", "not_open", "This count is not open.")
            qs = _visible(request)
            method, asset = "qr", None
            if d.get("code"):
                aid = assetqr.parse(d["code"], _secret())
                asset = qs.filter(pk=aid).first() if aid else None
            elif str(d.get("identifier") or "").strip():
                method = "typed"
                hits = list(qs.filter(identifier__iexact=str(d["identifier"]).strip()).filter(org_unit=st.org_unit)[:2])
                asset = hits[0] if len(hits) == 1 else None
            else:
                raise field_error("code", "required", "Scan a label or type a serial number.")
            if asset is None:
                record("stocktake.scan", request=request, entity_type="stocktake", entity_id=st.pk, outcome="denied", metadata={"result": "not_found"})
                return Response({"result": "not_found", "counts": _counts(st)})
            line = StocktakeLine.objects.select_for_update().filter(stocktake=st, asset=asset).first()
            now = timezone.now()
            if line is None:
                try:
                    with transaction.atomic():
                        line = StocktakeLine.objects.create(stocktake=st, asset=asset, expected=False, scanned_at=now, scanned_by_username=request.user.username,
                                                            method=method, status_at_scan=asset.status)
                except IntegrityError:
                    line = StocktakeLine.objects.get(stocktake=st, asset=asset)
                    return Response({"result": "already_scanned", "asset": _brief(asset), "counts": _counts(st)})
                result = "unexpected"
            elif line.scanned_at is not None:
                result = "already_scanned"
            else:
                StocktakeLine.objects.filter(pk=line.pk).update(scanned_at=now, scanned_by_username=request.user.username, method=method, status_at_scan=asset.status)
                result = "found"
            record("stocktake.scan", request=request, entity_type="stocktake", entity_id=st.pk, metadata={"result": result, "asset": str(asset.pk)})
            return Response({"result": result, "asset": _brief(asset), "counts": _counts(st)})

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def close(self, request, pk=None):
        """{version, note?}: closes the count and records the result. A note is required when anything was not found."""
        d = json_body(request)
        st = self._get(pk, lock=True, write=True)
        if st.version != require_version(d):
            raise VersionConflict()
        if st.state != "open":
            raise field_error("state", "not_open", "This count is not open.")
        counts = _counts(st)
        note = str(d.get("note") or "").strip()[:500]
        if counts["not_yet_found"] and not note:
            raise field_error("note", "required", "Say what is known about the items not found.")
        st.state, st.closed_at, st.closed_by_username, st.close_note, st.version = "closed", timezone.now(), request.user.username, note, st.version + 1
        st.result = {"counts": counts | {"not_found": counts["not_yet_found"]}}
        st.save()
        record("stocktake.close", request=request, entity_type="stocktake", entity_id=st.pk, metadata=counts)
        return Response(_st_out(st, lists=True))

    @action(detail=True, methods=["post"])
    @transaction.atomic
    def cancel(self, request, pk=None):
        d = json_body(request)
        st = self._get(pk, lock=True, write=True)
        if st.version != require_version(d):
            raise VersionConflict()
        if st.state != "open":
            raise field_error("state", "not_open", "This count is not open.")
        st.state, st.closed_at, st.closed_by_username, st.version = "cancelled", timezone.now(), request.user.username, st.version + 1
        st.close_note = str(d.get("note") or "").strip()[:500]
        st.save()
        record("stocktake.cancel", request=request, entity_type="stocktake", entity_id=st.pk)
        return Response(_st_out(st))


def svc_uuid(value):
    import uuid
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError, AttributeError):
        return False
