import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("personnel", "0012_strength_snapshot"),
    ]

    operations = [
        migrations.CreateModel(
            name="ServiceEndCase",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("kind", models.CharField(default="retirement", max_length=12)),
                ("planned_end_date", models.DateField()),
                ("reason", models.CharField(blank=True, max_length=300)),
                ("final_pay_confirmed_at", models.DateTimeField(blank=True, null=True)),
                ("final_pay_confirmed_by", models.CharField(blank=True, max_length=150)),
                ("final_pay_ref", models.CharField(blank=True, max_length=150)),
                ("withdrawn_at", models.DateTimeField(blank=True, null=True)),
                ("withdrawn_reason", models.CharField(blank=True, max_length=300)),
                ("opened_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("personnel", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="service_end", to="personnel.personnel")),
            ],
            options={"db_table": "personnel_service_end_cases", "ordering": ["planned_end_date", "id"]},
        ),
        migrations.AddIndex(
            model_name="serviceendcase",
            index=models.Index(fields=["planned_end_date"], name="svcend_planned"),
        ),
    ]
