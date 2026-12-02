"""Payroll integrity flags: gathers the facts, runs integrity_rules, keeps the flags, and serves the review screen.

REVIEW ONLY. Nothing here is called from payroll preparation, approval or payment, and nothing here writes to a payroll line, a payment
or a person's record. It is switched off until the institution confirms the policy item `integrity_checks` with the value "enabled"
(payroll.policy_confirm, with an authority reference). Reading and reviewing flags needs payroll.integrity; running a scan needs it at
headquarters. Every scan and every review is audited; the person a flag is about is never notified."""
import json
from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.permissions import ScopedPermission
from apps.attendance.models import AttendanceRecord
from apps.audit.services import record, record_read
from apps.core import crypto
from apps.core.concurrency import VersionConflict, require_version
from apps.core.errors import field_error
from apps.core.params import json_body, uuid_param
from apps.leave.models import LeaveRequest, RosterShift
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from . import integrity_rules as ir
from . import regional as reg
from . import services as svc
from .models import IntegrityFlag, IntegrityScan, PayrollLine, PaymentInstruction, PolicySetting

CODE = "payroll.integrity"
MAX_ROWS = 500
OUTCOMES = ("cleared", "referred")


def policy_state():
    rows = {p.key: p for p in PolicySetting.objects.filter(key__in=("integrity_checks", "integrity_months", "integrity_unpaid_leave_types"))}
    gate = rows.get("integrity_checks")
    enabled = bool(gate and gate.status == "confirmed" and gate.value.strip().lower() == "enabled")

    def value(key, default=""):
        p = rows.get(key)
        return p.value if p is not None and p.status == "confirmed" else default

    return enabled, {"months": value("integrity_months", str(ir.DEFAULT_MONTHS)), "unpaid_leave_types": value("integrity_unpaid_leave_types")}


def _month_bounds(months):
    import calendar
    from datetime import date
    first = date(months[0][0], months[0][1], 1)
    ly, lm = months[-1]
    return first, date(ly, lm, calendar.monthrange(ly, lm)[1])


def gather(months, params):
    """Facts for everyone paid in the window, in the shape integrity_rules.evaluate wants."""
    import calendar
    from datetime import date
    start, end = _month_bounds(months)
    wset = set(months)
    paid = defaultdict(set)
    for pid, y, m in (PayrollLine.objects.filter(kind="regular", run__status__in=("approved", "paid"), period__year__gte=months[0][0])
                      .values_list("personnel_id", "period__year", "period__month")):
        if (y, m) in wset:
            paid[pid].add((y, m))
    people = {p.pk: p for p in Personnel.objects.filter(pk__in=list(paid)).exclude(status__in=NOT_SERVING).select_related("account")}
    ids = list(people)
    att = defaultdict(dict)
    for r in (AttendanceRecord.objects.filter(personnel_id__in=ids, superseded_at__isnull=True, report_date__range=(start, end))
              .values("personnel_id", "report_date__year", "report_date__month").annotate(n=Count("id"), a=Count("id", filter=Q(status="absent")))):
        att[r["personnel_id"]][(r["report_date__year"], r["report_date__month"])] = (r["n"], r["a"])
    reporting_units = set(AttendanceRecord.objects.filter(superseded_at__isnull=True, report_date__range=(start, end)).values_list("org_unit_id", flat=True).distinct())
    leave_any, unpaid = set(), defaultdict(set)
    for pid, a, b, code in (LeaveRequest.objects.filter(personnel_id__in=ids, status="approved", start_date__lte=end, end_date__gte=start)
                            .values_list("personnel_id", "start_date", "end_date", "leave_type__code")):
        leave_any.add(pid)
        if code.lower() in params["unpaid_leave_types"]:
            for y, m in months:
                if a <= date(y, m, 1) and b >= date(y, m, calendar.monthrange(y, m)[1]):
                    unpaid[pid].add((y, m))
    roster = set(RosterShift.objects.filter(personnel_id__in=ids, duty_date__range=(start, end)).values_list("personnel_id", flat=True).distinct())
    rows = [{"id": pid, "service_number": p.service_number or "", "unit_id": p.org_unit_id, "unit_reports": p.org_unit_id in reporting_units, "paid": paid[pid],
             "attendance": att.get(pid, {}), "leave_any": pid in leave_any, "roster_any": pid in roster,
             "signed_in": bool(p.account_id and p.account.last_login and p.account.last_login.date() >= start),
             "unpaid_leave_months": unpaid.get(pid, set())} for pid, p in people.items()]
    last = months[-1]
    phones = defaultdict(list)
    for pid, p in people.items():
        key = ir.normalise_phone(p.phone)
        if key and last in paid[pid]:
            phones[key].append(pid)
    payees = defaultdict(set)
    for inst in (PaymentInstruction.objects.filter(kind="salary", personnel_id__in=ids, period_year__gte=months[0][0]).exclude(status__in=("cancelled", "failed"))
                 .only("personnel_id", "method", "period_year", "period_month", "recipient_details_enc")):
        if (inst.period_year, inst.period_month) not in wset:
            continue
        try:
            fp = ir.payee_fingerprint(inst.method, json.loads(crypto.decrypt(inst.recipient_details_enc)))
        except Exception:
            continue
        if fp:
            payees[fp].add(inst.personnel_id)
    return rows, people, {k: v for k, v in phones.items() if len(v) > 1}, {k: sorted(v, key=str) for k, v in payees.items() if len(v) > 1}


@transaction.atomic
def run_scan(user, request=None):
    enabled, raw = policy_state()
    if not enabled:
        raise svc.InvalidState("Payroll integrity checks are off. They switch on when the policy item 'integrity_checks' is confirmed as 'enabled' by the policy authority.")
    try:
        params = ir.clean_params(raw)
    except ValueError:
        raise svc.InvalidState("The confirmed 'integrity_months' value must be a whole number from 1 to 12.")
    periods = set(PayrollLine.objects.filter(kind="regular", run__status__in=("approved", "paid")).values_list("period__year", "period__month").distinct())
    months = ir.window_months(periods, params["months"])
    now = timezone.now()
    if not months:
        scan = IntegrityScan.objects.create(run_by_username=user.username, months=params["months"], window="", params=params)
        return scan, 0
    rows, people, phones, payees = gather(months, params)
    flags = ir.evaluate(rows, months, params, phones, payees)
    new = 0
    seen = set()
    for f in flags:
        p = people[f["person"]]
        obj, created = IntegrityFlag.objects.get_or_create(key=f["key"], defaults={
            "rule": f["rule"], "level": f["level"], "personnel": p, "org_unit_id": p.org_unit_id, "service_number": p.service_number or "",
            "period_year": f["period"][0], "period_month": f["period"][1], "detail": f["detail"], "last_seen_at": now})
        seen.add(obj.pk)
        if created:
            new += 1
        else:
            IntegrityFlag.objects.filter(pk=obj.pk).update(last_seen_at=now, detail=f["detail"], still_present=True)
    IntegrityFlag.objects.filter(status="open").exclude(pk__in=seen).update(still_present=False)
    scan = IntegrityScan.objects.create(run_by_username=user.username, months=params["months"], window=f"{ir.period_key(*months[0])}..{ir.period_key(*months[-1])}",
                                        people_checked=len(rows), flags_new=new, flags_open=IntegrityFlag.objects.filter(status="open", still_present=True).count(), params=params)
    if request is not None:
        record("payroll.integrity_scan", request=request, entity_type="integrity_scan", entity_id=scan.pk,
               metadata={"window": scan.window, "people": len(rows), "new": new})
    return scan, new


def _flag_out(f):
    p = f.personnel
    return {"id": str(f.pk), "rule": f.rule, "rule_text": ir.RULES.get(f.rule, f.rule), "level": f.level,
            "personnel": {"id": str(p.pk), "full_name": p.full_name, "service_number": f.service_number},
            "org_unit": {"id": str(f.org_unit_id), "code": f.org_unit.code, "name_en": f.org_unit.name_en, "name_so": f.org_unit.name_so},
            "period": ir.period_key(f.period_year, f.period_month), "detail": f.detail, "status": f.status, "still_present": f.still_present,
            "first_seen_at": f.first_seen_at, "last_seen_at": f.last_seen_at, "reviewed_by": f.reviewed_by_username, "reviewed_at": f.reviewed_at,
            "review_note": f.review_note, "version": f.version}


class IntegrityViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    lookup_value_regex = r"[0-9a-f\-]{36}"
    permission_map = {"list": (CODE, "any"), "scan": (CODE, "global"), "review": (CODE, "any"), "scans": (CODE, "global")}
    queryset = IntegrityFlag.objects.none()

    def list(self, request):
        enabled, raw = policy_state()
        qs = reg.narrow(request.user, (CODE,), IntegrityFlag.objects.select_related("personnel", "org_unit"), "org_unit__")
        p = request.query_params
        if p.get("status") in ("open", "cleared", "referred"):
            qs = qs.filter(status=p["status"])
        if p.get("rule") in ir.RULES:
            qs = qs.filter(rule=p["rule"])
        uid = uuid_param(request, "org_unit")
        if uid:
            from apps.organization.models import OrganizationalUnit
            u = OrganizationalUnit.objects.filter(pk=uid).first()
            qs = qs.filter(org_unit__path__startswith=u.path) if u else qs.none()
        rows = list(qs.order_by("status", "-last_seen_at")[:MAX_ROWS])
        record_read(request, "payroll.read_integrity_flags", entity_type="integrity_flag", count=len(rows))
        last = IntegrityScan.objects.first()
        return Response({"enabled": enabled, "rules": ir.RULES, "settings": raw,
                         "last_scan": None if last is None else {"at": last.created_at, "by": last.run_by_username, "window": last.window, "people": last.people_checked,
                                                                 "new": last.flags_new, "open": last.flags_open},
                         "results": [_flag_out(f) for f in rows],
                         "note": "A flag is a question for a reviewer, not a finding. It never changes, holds or blocks a payment, and the person is not told."})

    @action(detail=False, methods=["post"])
    def scan(self, request):
        scan, new = run_scan(request.user, request)
        return Response({"window": scan.window, "people_checked": scan.people_checked, "new_flags": new, "open_flags": scan.flags_open}, status=201)

    @action(detail=False, methods=["get"])
    def scans(self, request):
        rows = IntegrityScan.objects.all()[:50]
        return Response({"results": [{"at": s.created_at, "by": s.run_by_username, "window": s.window, "people": s.people_checked, "new": s.flags_new, "open": s.flags_open}
                                     for s in rows]})

    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        """{outcome: cleared|referred, note, version}. 'cleared': looked into, nothing to act on. 'referred': passed to the proper authority
        outside this system. Either way nothing else happens automatically."""
        d = json_body(request)
        if d.get("outcome") not in OUTCOMES:
            raise field_error("outcome", "invalid", "Choose cleared or referred.")
        note = str(d.get("note") or "").strip()[:500]
        if not note:
            raise field_error("note", "required", "Say what you found.")
        with transaction.atomic():
            qs = reg.narrow(request.user, (CODE,), IntegrityFlag.objects.all(), "org_unit__")
            f = qs.select_for_update().filter(pk=pk).first()
            if f is None:
                from django.http import Http404
                raise Http404
            if f.version != require_version(d):
                raise VersionConflict()
            if f.status != "open":
                raise field_error("status", "already_reviewed", "This flag has already been reviewed.")
            IntegrityFlag.objects.filter(pk=f.pk).update(status=d["outcome"], reviewed_by_id=request.user.pk, reviewed_by_username=request.user.username,
                                                         reviewed_at=timezone.now(), review_note=note, version=f.version + 1)
            record("payroll.integrity_review", request=request, entity_type="integrity_flag", entity_id=f.pk, metadata={"rule": f.rule, "outcome": d["outcome"]})
        return Response(_flag_out(IntegrityFlag.objects.select_related("personnel", "org_unit").get(pk=pk)))
