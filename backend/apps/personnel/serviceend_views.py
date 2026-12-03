"""Retirement and service-end pipeline: people approaching the end of service and the handover still to do.

The rules are in serviceend.py. Listing and recording need personnel.manage (the same gate as the profile, where the date of birth and the
weapon ID live), narrowed to the caller's unit scope and the restricted-department gate. Confirming the final pay needs payroll.view, so
finance, not the personnel officer, says the money is settled. Nothing here changes a person's status, weapon, vehicle or login: it lists
what is still open. Every read and change is audited, and dates of birth are never returned, only the date derived from the retirement age.
"""
import json
from datetime import date

from django.conf import settings
from django.db.models import Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record, record_read
from apps.core import crypto
from apps.core.errors import field_error
from apps.core.params import json_body, uuid_param
from apps.organization import profiles as org_profiles
from apps.organization.models import OrganizationalUnit
from apps.vehicles.models import Vehicle
from apps.weapons.models import WeaponCustody

from . import serviceend
from .models import Personnel, PersonnelProfile, ServiceEndCase
from .services import NOT_SERVING

KINDS = ("retirement", "discharge", "other")
MAX_CASES = 1000
MAX_PEOPLE = 20000


def _uid(v):
    import uuid
    try:
        return str(uuid.UUID(str(v)))
    except (ValueError, TypeError, AttributeError):
        return None


def _people(user, code, unit_id=None):
    q = scope.unit_scope_q(user, code, "org_unit__")
    if q is None:
        return Personnel.objects.none()
    qs = org_profiles.apply_roster_gate(user, Personnel.objects.filter(q))
    if unit_id:
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first()
        qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
    return qs


def _brief(p):
    return {"id": str(p.pk), "full_name": p.full_name, "service_number": p.service_number or "", "unit": p.org_unit.code,
            "unit_name": p.org_unit.name_en, "status": p.status}


def _facts(person_ids):
    """Open weapon custody and vehicles named to each person (as driver or custodian). Counts only."""
    weapons = {}
    for pid in WeaponCustody.objects.filter(personnel_id__in=person_ids, returned_at__isnull=True).values_list("personnel_id", flat=True):
        weapons[pid] = weapons.get(pid, 0) + 1
    vehicles = {}
    rows = (Vehicle.objects.filter(Q(driver_id__in=person_ids) | Q(custodian_id__in=person_ids)).exclude(status="decommissioned")
            .values_list("id", "driver_id", "custodian_id"))
    for vid, d, c in rows:
        for pid in {d, c}:
            if pid in person_ids:
                vehicles.setdefault(pid, set()).add(vid)
    return weapons, {k: len(v) for k, v in vehicles.items()}


def pipeline_result(user, unit_id=None, today=None, soon_days=serviceend.SOON_DAYS):
    """The cases (and, when a retirement age is set, the age-based suggestions) for the people `user` may manage. Shared by the page and the digest."""
    today = today or timezone.localdate()
    people = _people(user, "personnel.manage", unit_id)
    cases = list(ServiceEndCase.objects.filter(personnel__in=people, withdrawn_at__isnull=True)
                 .select_related("personnel__org_unit", "personnel__account").order_by("planned_end_date", "id")[:MAX_CASES])
    ids = {c.personnel_id for c in cases}
    weapons, vehicles = _facts(ids)
    rows = []
    for c in cases:
        p = c.personnel
        cl = serviceend.checklist(weapons.get(p.pk, 0), vehicles.get(p.pk, 0), bool(p.account_id and p.account.is_active), bool(c.final_pay_confirmed_at))
        left = p.status in NOT_SERVING
        rows.append({"id": str(c.pk), "personnel": _brief(p), "kind": c.kind, "planned_end_date": c.planned_end_date.isoformat(),
                     "days": (c.planned_end_date - today).days, "reason": c.reason, "stage": serviceend.stage(c.planned_end_date, today, cl["ready"], left, soon_days),
                     "checklist": cl, "final_pay": {"confirmed_at": c.final_pay_confirmed_at.isoformat() if c.final_pay_confirmed_at else None,
                                                    "by": c.final_pay_confirmed_by, "ref": c.final_pay_ref}})
    rows.sort(key=lambda r: (serviceend.ORDER[r["stage"]], r["planned_end_date"], r["id"]))
    return {"cases": rows, "summary": serviceend.summarise(rows)}


def suggestion_rows(user, age, unit_id=None, today=None, within_days=serviceend.SOON_DAYS):
    """People who reach `age` within `within_days` (or already have) and have no live case. Reads the encrypted profile for serving people in
    scope; only the derived date and age are returned, never the date of birth."""
    if not age:
        return []
    today = today or timezone.localdate()
    people = _people(user, "personnel.manage", unit_id).exclude(status__in=NOT_SERVING)
    listed = set(ServiceEndCase.objects.filter(withdrawn_at__isnull=True).values_list("personnel_id", flat=True))
    by_id = {p.pk: p for p in people.select_related("org_unit")[:MAX_PEOPLE]}
    dobs = []
    for pid, blob in PersonnelProfile.objects.filter(personnel_id__in=list(by_id)).exclude(data_enc="").values_list("personnel_id", "data_enc"):
        try:
            dob = json.loads(crypto.decrypt(blob)).get("date_of_birth")
        except Exception:
            continue
        if dob:
            dobs.append({"id": pid, "date_of_birth": dob})
    out = []
    for s in serviceend.suggestions(dobs, today, age, within_days, listed=listed):
        out.append({**s, "id": str(s["id"]), "personnel": _brief(by_id[s["id"]])})
    return out


class ServiceEndViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    permission_map = {"pipeline": ("personnel.manage", "any"), "open": ("personnel.manage", "any"), "edit": ("personnel.manage", "any"),
                      "withdraw": ("personnel.manage", "any"), "people": ("personnel.manage", "any"), "handover": ("personnel.manage", "any"), "confirm_pay": ("payroll.view", "any")}
    queryset = ServiceEndCase.objects.none()

    @action(detail=False, methods=["get"])
    def pipeline(self, request):
        """?org_unit=<id> &soon_days=<7-365> &age=<40-75> (overrides the server's retirement age for this view)."""
        try:
            soon = max(7, min(365, int(request.query_params.get("soon_days") or serviceend.SOON_DAYS)))
            age = int(request.query_params.get("age") or getattr(settings, "RETIREMENT_AGE", 0) or 0)
        except ValueError:
            raise field_error("age", "invalid", "Enter a whole number.")
        if age and not 40 <= age <= 75:
            raise field_error("age", "out_of_range", "Enter an age from 40 to 75, or leave it empty.")
        unit = uuid_param(request, "org_unit")
        res = pipeline_result(request.user, unit, soon_days=soon)
        sugg = suggestion_rows(request.user, age, unit, within_days=soon)
        record_read(request, "personnel.read_service_end", entity_type="personnel_service_end", count=len(res["cases"]) + len(sugg))
        return Response({**res, "retirement_age": age or None, "suggestions": sugg, "soon_days": soon,
                         "note": "This lists what is still open. It does not change anyone's status, weapon, vehicle or login. The retirement age is "
                                 "set by the institution (server setting RETIREMENT_AGE); with none set, nobody is suggested from age alone."})

    @action(detail=False, methods=["get"])
    def people(self, request):
        """?q= (2+ letters): serving people the caller may manage, to pick from when opening a case. Opens no personnel record."""
        s = (request.query_params.get("q") or "").strip()[:60]
        if len(s) < 2:
            return Response({"results": []})
        qs = (_people(request.user, "personnel.manage").exclude(status__in=NOT_SERVING)
              .filter(Q(full_name__icontains=s) | Q(service_number__icontains=s)).select_related("org_unit").order_by("full_name")[:20])
        return Response({"results": [_brief(p) for p in qs]})

    @action(detail=False, methods=["get"])
    def handover(self, request):
        """?personnel=<id>: what is still with a person before a posting, read from the records: open weapon custody and vehicles named to
        them as driver or custodian (counts only). The login is not listed: a transfer does not end it. Used when reviewing a transfer; it
        changes nothing and never blocks the transfer."""
        pid = _uid(request.query_params.get("personnel"))
        person = _people(request.user, "personnel.manage").select_related("org_unit").filter(pk=pid).first() if pid else None
        if person is None or not scope.can(request.user, "personnel.manage", unit=person.org_unit):
            raise field_error("personnel", "not_found", "That person was not found in your scope.")
        weapons, vehicles = _facts({person.pk})
        record_read(request, "personnel.read_handover", entity_type="personnel", entity_id=person.pk, count=1)
        w, v = weapons.get(person.pk, 0), vehicles.get(person.pk, 0)
        return Response({"personnel": str(person.pk), "weapon": w, "vehicle": v, "open": int(w > 0) + int(v > 0)})

    def _case(self, request, pk, code):
        c = (ServiceEndCase.objects.filter(pk=_uid(pk), personnel__in=_people(request.user, code), withdrawn_at__isnull=True)
             .select_related("personnel__org_unit", "personnel__account").first())
        if c is None or not scope.can(request.user, code, unit=c.personnel.org_unit):
            raise field_error("id", "not_found", "That case was not found in your scope.")
        return c

    def _one(self, request, case):
        res = pipeline_result(request.user, None) if scope.unit_scope_q(request.user, "personnel.manage", "org_unit__") is not None else {"cases": []}
        row = next((r for r in res["cases"] if r["id"] == str(case.pk)), None)
        return row or {"id": str(case.pk)}

    @staticmethod
    def _fields(d, partial):
        out = {}
        if "planned_end_date" in d or not partial:
            v = d.get("planned_end_date")
            try:
                out["planned_end_date"] = date.fromisoformat(str(v)[:10])
            except (ValueError, TypeError):
                raise field_error("planned_end_date", "invalid", "Enter the planned date as YYYY-MM-DD.")
        if "kind" in d or not partial:
            k = d.get("kind") or "retirement"
            if k not in KINDS:
                raise field_error("kind", "invalid", "Choose retirement, discharge or other.")
            out["kind"] = k
        if "reason" in d:
            out["reason"] = str(d.get("reason") or "").strip()[:300]
        return out

    @action(detail=False, methods=["post"])
    def open(self, request):
        """{personnel, planned_end_date, kind?, reason?}: put a serving person into the pipeline. A withdrawn case is reopened."""
        d = json_body(request)
        pid = _uid(d.get("personnel"))
        person = _people(request.user, "personnel.manage").select_related("org_unit").filter(pk=pid).first() if pid else None
        if person is None or not scope.can(request.user, "personnel.manage", unit=person.org_unit):
            raise field_error("personnel", "out_of_scope", "That person is outside your scope.")
        if person.status in NOT_SERVING:
            raise field_error("personnel", "not_serving", "This person has already left the service.")
        f = self._fields(d, partial=False)
        existing = ServiceEndCase.objects.filter(personnel=person).first()
        if existing and not existing.withdrawn_at:
            raise field_error("personnel", "already_open", "This person is already in the pipeline.")
        if existing:
            for k, v in f.items():
                setattr(existing, k, v)
            existing.withdrawn_at, existing.withdrawn_reason = None, ""
            existing.final_pay_confirmed_at, existing.final_pay_confirmed_by, existing.final_pay_ref = None, "", ""
            existing.reason = f.get("reason", "")
            existing.opened_by_username = request.user.username
            existing.save()
            case = existing
        else:
            case = ServiceEndCase.objects.create(personnel=person, opened_by_username=request.user.username, **f)
        record("personnel.service_end_open", request=request, entity_type="personnel", entity_id=person.pk,
               metadata={"kind": case.kind, "planned_end_date": case.planned_end_date.isoformat()})
        return Response(self._one(request, case), status=201)

    @action(detail=True, methods=["post"])
    def edit(self, request, pk=None):
        """{planned_end_date?, kind?, reason?}"""
        case = self._case(request, pk, "personnel.manage")
        f = self._fields(json_body(request), partial=True)
        for k, v in f.items():
            setattr(case, k, v)
        case.save()
        record("personnel.service_end_edit", request=request, entity_type="personnel", entity_id=case.personnel_id, metadata={"fields": sorted(f)})
        return Response(self._one(request, case))

    @action(detail=True, methods=["post"])
    def withdraw(self, request, pk=None):
        """{reason}: call the case off (the person stays in service). The row is kept."""
        case = self._case(request, pk, "personnel.manage")
        reason = str(json_body(request).get("reason") or "").strip()[:300]
        if not reason:
            raise field_error("reason", "required", "Give a reason.")
        case.withdrawn_at, case.withdrawn_reason = timezone.now(), reason
        case.save(update_fields=["withdrawn_at", "withdrawn_reason", "updated_at"])
        record("personnel.service_end_withdraw", request=request, entity_type="personnel", entity_id=case.personnel_id)
        return Response({"id": str(case.pk), "withdrawn": True})

    @action(detail=True, methods=["post"], url_path="confirm-pay")
    def confirm_pay(self, request, pk=None):
        """{ref} confirms the final pay is settled (a reference is required); {undo: true} takes the confirmation back. Needs payroll.view."""
        case = self._case(request, pk, "payroll.view")
        d = json_body(request)
        if d.get("undo"):
            case.final_pay_confirmed_at, case.final_pay_confirmed_by, case.final_pay_ref = None, "", ""
        else:
            ref = str(d.get("ref") or "").strip()[:150]
            if not ref:
                raise field_error("ref", "required", "Give the payment reference.")
            case.final_pay_confirmed_at, case.final_pay_confirmed_by, case.final_pay_ref = timezone.now(), request.user.username, ref
        case.save()
        record("personnel.service_end_final_pay", request=request, entity_type="personnel", entity_id=case.personnel_id,
               metadata={"confirmed": case.final_pay_confirmed_at is not None})
        return Response({"id": str(case.pk), "confirmed": case.final_pay_confirmed_at is not None})
