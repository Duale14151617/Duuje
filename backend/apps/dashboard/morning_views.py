"""GET /api/v1/morning/?org_unit=<id>: the commander's morning page for one unit (default: the caller's own unit). Read-only; audited."""
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit.services import record_read
from apps.core.errors import field_error
from apps.core.params import uuid_param
from apps.organization.models import OrganizationalUnit

from . import morning


class MorningView(APIView):
    def get(self, request):
        unit_id = uuid_param(request, "org_unit")
        unit = OrganizationalUnit.objects.filter(pk=unit_id).first() if unit_id else getattr(getattr(request.user, "personnel_record", None), "org_unit", None)
        if unit is None:
            raise field_error("org_unit", "required", "Choose a unit.")
        data = morning.build(request.user, unit)
        if all(v in (None, [], {}) for v in data["sections"].values()):
            raise field_error("org_unit", "out_of_scope", "That unit is outside your scope.")
        record_read(request, "dashboard.read_morning", entity_type="dashboard_morning", org_unit=unit, count=data["attention"])
        return Response(data)
