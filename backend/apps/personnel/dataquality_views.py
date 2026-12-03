"""Record-quality report for the people the caller may see. Read-only; it only asks whether fields are present and never reads
encrypted personal data. Needs personnel.view, narrowed to the caller's unit scope and the restricted-department gate; audited."""
from django.db.models import Exists, OuterRef
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts import scope
from apps.accounts.permissions import ScopedPermission
from apps.audit.services import record_read
from apps.core.params import uuid_param
from apps.organization import profiles as org_profiles
from apps.organization.models import OrganizationalUnit

from . import dataquality
from .models import Personnel, PersonnelProfile

MAX_PEOPLE = 20000


def quality_result(user, unit_id=None, show=dataquality.SHOW):
    """The record-quality analysis for the people `user` may see (optionally under one unit). Returns (result, people_examined).
    Shared by the page and the weekly digest."""
    q = scope.unit_scope_q(user, "personnel.view", "org_unit__")
    if q is None:
        return dataquality.evaluate([], show), 0
    qs = org_profiles.apply_roster_gate(user, Personnel.objects.filter(q))
    if unit_id:
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first()
        qs = qs.filter(org_unit__path__startswith=unit.path) if unit else qs.none()
    # presence only: the encrypted columns are tested with EXISTS and never loaded
    qs = qs.annotate(
        has_profile=Exists(PersonnelProfile.objects.filter(personnel_id=OuterRef("pk")).exclude(data_enc="")),
        has_photo=Exists(PersonnelProfile.objects.filter(personnel_id=OuterRef("pk"), photo_enc__isnull=False)),
    )
    rows = []
    for p in qs.select_related("org_unit", "account").order_by("org_unit__path", "full_name", "id")[:MAX_PEOPLE]:
        rows.append({"id": str(p.pk), "full_name": p.full_name, "name_key": p.name_key, "service_number": p.service_number or "",
                     "phone_key": p.phone_key, "unit": p.org_unit.code, "unit_name": p.org_unit.name_en, "status": p.status,
                     "has_profile": p.has_profile, "has_photo": p.has_photo,
                     "has_account_active": bool(p.account_id and p.account.is_active)})
    return dataquality.evaluate(rows, show), len(rows)


class DataQualityViewSet(viewsets.GenericViewSet):
    permission_classes = [ScopedPermission]
    permission_map = {"report": ("personnel.view", "any")}
    queryset = Personnel.objects.none()

    @action(detail=False, methods=["get"])
    def report(self, request):
        """?org_unit=<id> (a unit and everything below it) &show=<1-200> (people listed per check; counts are always complete)."""
        try:
            show = max(1, min(200, int(request.query_params.get("show") or dataquality.SHOW)))
        except ValueError:
            show = dataquality.SHOW
        result, n = quality_result(request.user, uuid_param(request, "org_unit"), show)
        record_read(request, "personnel.read_data_quality", entity_type="personnel_data_quality", count=n)
        return Response({**result, "limited": n >= MAX_PEOPLE,
                         "note": "A flag asks the record keeper to look. Families and posts sometimes share a phone, and two people can have the "
                                 "same name. Nothing here changes a record."})
