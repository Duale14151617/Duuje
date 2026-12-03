import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("personnel", "0012_strength_snapshot"),
        ("training", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Qualification",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=30, unique=True)),
                ("name_en", models.CharField(max_length=120)),
                ("name_so", models.CharField(blank=True, max_length=120)),
                ("valid_months", models.PositiveSmallIntegerField(default=0)),
                ("required", models.BooleanField(default=False)),
                ("active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"db_table": "training_qualifications", "ordering": ["code"]},
        ),
        migrations.AddConstraint(
            model_name="qualification",
            constraint=models.CheckConstraint(condition=models.Q(("valid_months__lte", 120)), name="qual_valid_months_range"),
        ),
        migrations.CreateModel(
            name="PersonQualification",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("awarded_on", models.DateField()),
                ("expires_on", models.DateField(blank=True, null=True)),
                ("ref", models.CharField(blank=True, max_length=80)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_reason", models.CharField(blank=True, max_length=300)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("personnel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="qualifications", to="personnel.personnel")),
                ("qualification", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="holders", to="training.qualification")),
            ],
            options={"db_table": "training_person_qualifications", "ordering": ["personnel_id", "qualification_id"]},
        ),
        migrations.AddConstraint(
            model_name="personqualification",
            constraint=models.UniqueConstraint(condition=models.Q(("revoked_at__isnull", True)), fields=("personnel", "qualification"), name="personqual_one_live"),
        ),
        migrations.AddConstraint(
            model_name="personqualification",
            constraint=models.CheckConstraint(condition=models.Q(("expires_on__isnull", True), ("expires_on__gte", models.F("awarded_on")), _connector="OR"),
                                              name="personqual_dates_ordered"),
        ),
    ]
