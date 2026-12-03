import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0015_wadi_warnings_and_convoys"),
    ]

    operations = [
        migrations.CreateModel(
            name="ServiceInterval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("every_km", models.PositiveIntegerField(default=0)),
                ("every_months", models.PositiveSmallIntegerField(default=0)),
                ("updated_by_username", models.CharField(blank=True, max_length=150)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("category", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="service_interval", to="vehicles.vehiclecategory")),
            ],
            options={"db_table": "vehicle_service_intervals"},
        ),
        migrations.AddConstraint(
            model_name="serviceinterval",
            constraint=models.CheckConstraint(condition=models.Q(("every_km__lte", 200000)), name="vehservint_km_range"),
        ),
        migrations.AddConstraint(
            model_name="serviceinterval",
            constraint=models.CheckConstraint(condition=models.Q(("every_months__lte", 60)), name="vehservint_months_range"),
        ),
    ]
