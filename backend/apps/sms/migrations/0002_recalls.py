import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("organization", "0015_remove_stray_draft_structure_change"),
        ("personnel", "0012_strength_snapshot"),
        ("sms", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="SmsRecall",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("body", models.CharField(max_length=120)),
                ("code", models.CharField(max_length=4)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("last_reminder_at", models.DateTimeField(blank=True, null=True)),
                ("closed_at", models.DateTimeField(blank=True, null=True)),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
            ],
            options={"db_table": "sms_recalls", "ordering": ["-created_at"]},
        ),
        migrations.AddIndex(
            model_name="smsrecall",
            index=models.Index(fields=["code", "closed_at"], name="sms_recall_code_idx"),
        ),
        migrations.CreateModel(
            name="SmsRecallRecipient",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("phone_key", models.CharField(blank=True, max_length=20)),
                ("send_status", models.CharField(default="queued", max_length=10)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
                ("replied_at", models.DateTimeField(blank=True, null=True)),
                ("personnel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="personnel.personnel")),
                ("recall", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="recipients", to="sms.smsrecall")),
            ],
            options={"db_table": "sms_recall_recipients"},
        ),
        migrations.AddConstraint(
            model_name="smsrecallrecipient",
            constraint=models.UniqueConstraint(fields=("recall", "personnel"), name="sms_recall_one_row_per_person"),
        ),
    ]
