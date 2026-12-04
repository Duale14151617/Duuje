import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("personnel", "0012_strength_snapshot"),
        ("vehicles", "0017_driver_authorisations"),
    ]

    operations = [
        migrations.CreateModel(
            name="VehicleIncident",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("client_id", models.UUIDField(unique=True)),
                ("occurred_at", models.DateTimeField()),
                ("kind", models.CharField(max_length=10)),
                ("severity", models.CharField(max_length=10)),
                ("description", models.CharField(max_length=1000)),
                ("location", models.CharField(blank=True, max_length=200)),
                ("injuries", models.BooleanField(default=False)),
                ("status", models.CharField(default="reported", max_length=10)),
                ("reported_by_username", models.CharField(blank=True, max_length=150)),
                ("assessed_by_username", models.CharField(blank=True, max_length=150)),
                ("assessed_note", models.CharField(blank=True, max_length=1000)),
                ("assessed_at", models.DateTimeField(blank=True, null=True)),
                ("closed_by_username", models.CharField(blank=True, max_length=150)),
                ("closed_note", models.CharField(blank=True, max_length=1000)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("driver", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="personnel.personnel")),
                ("maintenance", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="incidents", to="vehicles.maintenancerecord")),
                ("vehicle", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="incidents", to="vehicles.vehicle")),
            ],
            options={"db_table": "vehicle_incidents", "ordering": ["-occurred_at", "-created_at"]},
        ),
        migrations.AddIndex(model_name="vehicleincident", index=models.Index(fields=["vehicle", "-occurred_at"], name="vehinc_vehicle_idx")),
        migrations.AddIndex(model_name="vehicleincident", index=models.Index(fields=["status", "-occurred_at"], name="vehinc_status_idx")),
    ]
