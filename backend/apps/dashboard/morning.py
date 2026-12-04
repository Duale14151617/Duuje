"""The commander's morning page: one unit, one screen. Today's attendance, what is coming due, vehicle and people flags, and open recalls,
assembled from the same rules the individual pages use (nothing is recomputed differently here). Each section is shown only if the caller
may see that area for the unit; otherwise it is null and the page leaves it out. Counts only: names are on the pages the links open."""
from django.utils import timezone

from apps.accounts import scope
from apps.leave import services as leave_services
from apps.personnel.models import Personnel
from apps.personnel.services import NOT_SERVING

from . import morning_logic
from .due import due_soon


def _attendance(user, unit, today):
    from apps.attendance.models import AttendanceRecord
    if not scope.can(user, "attendance.view", unit=unit):
        return None
    people = Personnel.objects.filter(org_unit__path__startswith=unit.path)
    serving_qs = people.exclude(status__in=NOT_SERVING)
    serving = serving_qs.count()
    from django.db.models import Count
    att = {s: n for s, n in AttendanceRecord.objects.filter(org_unit__path__startswith=unit.path, report_date=today, superseded_at__isnull=True)
           .values_list("status").annotate(n=Count("id"))}
    from_leave = leave_services.unrecorded_leave_days(serving_qs, today, today, AttendanceRecord)
    on_leave = att.get("on_leave", 0) + from_leave
    recorded = sum(att.values()) + from_leave
    return {"serving": serving, "present": att.get("present", 0), "absent": att.get("absent", 0), "on_leave": on_leave, "not_recorded": max(0, serving - recorded)}


def _vehicles(user, unit):
    if not scope.can(user, "vehicles.view", unit=unit):
        return None
    from apps.vehicles import servicedue
    from apps.vehicles.driverauth_views import driver_check_result
    from apps.vehicles.fuelcheck_views import service_due_result
    from apps.vehicles.incident_views import incident_summary
    return {"service": service_due_result(user, unit.pk, dict(servicedue.DEFAULTS))["summary"], "drivers": driver_check_result(user, unit.pk)["summary"],
            "incidents": incident_summary(user, unit)}


def _people(user, unit):
    out = {}
    if scope.can(user, "training.view", unit=unit):
        from apps.training.qualification_views import currency_result
        out["qualifications"] = currency_result(user, unit.pk, show=1)["summary"]
    if scope.can(user, "personnel.manage", unit=unit):
        from apps.personnel.serviceend_views import pipeline_result
        out["service_end"] = pipeline_result(user, unit.pk)["summary"]
    if scope.can(user, "personnel.view", unit=unit):
        from apps.personnel.dataquality_views import quality_result
        out["record_quality"] = quality_result(user, unit.pk)[0]["summary"]
    return out or None


def _recalls(user, unit):
    if not scope.can(user, "sms.view", unit=unit):
        return None
    from apps.sms import recall as rc
    from apps.sms.models import SmsRecall
    rows = []
    for r in SmsRecall.objects.filter(org_unit__path__startswith=unit.path, closed_at__isnull=True).select_related("org_unit").order_by("-created_at")[:10]:
        s = rc.summarise([{"replied_at": x.replied_at, "send_status": x.send_status} for x in r.recipients.all()])
        rows.append({"id": str(r.pk), "unit": r.org_unit.code, "body": r.body, "created_at": r.created_at.isoformat(), **s})
    return rows


def build(user, unit):
    now = timezone.now()
    today = timezone.localdate(now)
    due = due_soon(user, now, unit=unit)["groups"]
    sections = {"attendance": _attendance(user, unit, today),
                "due": [{"kind": g["kind"], "count": g["count"], "link": g["link"]} for g in due if g["count"]],
                "vehicles": _vehicles(user, unit), "people": _people(user, unit), "recalls": _recalls(user, unit)}
    return {"unit": {"id": str(unit.pk), "code": unit.code, "name_en": unit.name_en, "name_so": unit.name_so}, "date": today.isoformat(), "as_of": now.isoformat(),
            "attention": morning_logic.attention(sections), "sections": sections}
