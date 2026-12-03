import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("personnel", "0012_strength_snapshot"),
        ("vehicles", "0016_service_intervals"),
    ]

    operations = [
        migrations.CreateModel(
            name="DriverAuthorisation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("licence_ref", models.CharField(blank=True, max_length=60)),
                ("issued_on", models.DateField(blank=True, null=True)),
                ("expires_on", models.DateField(blank=True, null=True)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_reason", models.CharField(blank=True, max_length=300)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="vehicles.vehiclecategory")),
                ("personnel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="driver_authorisations", to="personnel.personnel")),
            ],
            options={"db_table": "vehicle_driver_authorisations", "ordering": ["personnel_id", "category_id"]},
        ),
        migrations.AddConstraint(
            model_name="driverauthorisation",
            constraint=models.UniqueConstraint(condition=models.Q(("revoked_at__isnull", True)), fields=("personnel", "category"), name="driverauth_one_live"),
        ),
        migrations.AddConstraint(
            model_name="driverauthorisation",
            constraint=models.CheckConstraint(
                condition=models.Q(("expires_on__isnull", True), ("issued_on__isnull", True), ("expires_on__gte", models.F("issued_on")), _connector="OR"),
                name="driverauth_dates_ordered"),
        ),
    ]
