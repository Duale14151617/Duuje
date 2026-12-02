import uuid

import django.db.models.deletion
from django.db import migrations, models

from apps.core.db_triggers import append_only_trigger


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0006_widen_payment_event_status"),
        ("personnel", "0008_attendance_support_category"),
        ("organization", "0015_remove_stray_draft_structure_change"),
    ]

    operations = [
        migrations.CreateModel(
            name="IntegrityScan",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("run_by_username", models.CharField(max_length=150)),
                ("months", models.PositiveSmallIntegerField()),
                ("window", models.CharField(max_length=20)),
                ("people_checked", models.PositiveIntegerField(default=0)),
                ("flags_new", models.PositiveIntegerField(default=0)),
                ("flags_open", models.PositiveIntegerField(default=0)),
                ("params", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"db_table": "payroll_integrity_scans", "ordering": ["-created_at"]},
        ),
        append_only_trigger("payroll_integrity_scans"),
        migrations.CreateModel(
            name="IntegrityFlag",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("key", models.CharField(max_length=160, unique=True)),
                ("rule", models.CharField(max_length=24)),
                ("level", models.CharField(default="review", max_length=8)),
                ("service_number", models.CharField(blank=True, max_length=32)),
                ("period_year", models.PositiveSmallIntegerField()),
                ("period_month", models.PositiveSmallIntegerField()),
                ("detail", models.JSONField(blank=True, default=dict)),
                ("status", models.CharField(default="open", max_length=10)),
                ("still_present", models.BooleanField(default=True)),
                ("first_seen_at", models.DateTimeField(auto_now_add=True)),
                ("last_seen_at", models.DateTimeField()),
                ("reviewed_by_id", models.UUIDField(blank=True, null=True)),
                ("reviewed_by_username", models.CharField(blank=True, max_length=150)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("review_note", models.CharField(blank=True, max_length=500)),
                ("version", models.PositiveIntegerField(default=1)),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
                ("personnel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="integrity_flags", to="personnel.personnel")),
            ],
            options={"db_table": "payroll_integrity_flags", "ordering": ["status", "-last_seen_at"]},
        ),
        migrations.AddIndex(model_name="integrityflag", index=models.Index(fields=["status", "rule"], name="integflag_status_rule_idx")),
    ]
