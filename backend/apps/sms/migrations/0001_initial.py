import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [("organization", "0015_remove_stray_draft_structure_change")]

    operations = [
        migrations.CreateModel(
            name="SmsSender",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("phone_key", models.CharField(max_length=20)),
                ("label", models.CharField(blank=True, max_length=100)),
                ("active", models.BooleanField(default=True)),
                ("created_by_username", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("switched_off_at", models.DateTimeField(blank=True, null=True)),
                ("version", models.PositiveIntegerField(default=1)),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
            ],
            options={"db_table": "sms_senders", "ordering": ["org_unit_id", "label"]},
        ),
        migrations.AddConstraint(model_name="smssender", constraint=models.UniqueConstraint(condition=models.Q(("active", True)), fields=("phone_key",), name="sms_one_active_sender_per_phone")),
        migrations.CreateModel(
            name="SmsMessage",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("direction", models.CharField(max_length=3)),
                ("phone_key", models.CharField(max_length=20)),
                ("body", models.CharField(blank=True, max_length=480)),
                ("command", models.CharField(blank=True, max_length=8)),
                ("status", models.CharField(default="received", max_length=10)),
                ("note", models.CharField(blank=True, max_length=200)),
                ("provider_ref", models.CharField(blank=True, max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={"db_table": "sms_messages", "ordering": ["-created_at"]},
        ),
        migrations.AddIndex(model_name="smsmessage", index=models.Index(fields=["phone_key", "created_at"], name="sms_msg_phone_time_idx")),
        migrations.AddIndex(model_name="smsmessage", index=models.Index(fields=["created_at"], name="sms_msg_time_idx")),
        migrations.CreateModel(
            name="SmsStrengthReport",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("report_date", models.DateField()),
                ("present", models.PositiveIntegerField()),
                ("absent", models.PositiveIntegerField()),
                ("on_leave", models.PositiveIntegerField()),
                ("received_at", models.DateTimeField(auto_now_add=True)),
                ("superseded_at", models.DateTimeField(blank=True, null=True)),
                ("org_unit", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="organization.organizationalunit")),
                ("sender", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="sms.smssender")),
            ],
            options={"db_table": "sms_strength_reports", "ordering": ["-report_date", "-received_at"]},
        ),
        migrations.AddIndex(model_name="smsstrengthreport", index=models.Index(fields=["org_unit", "report_date"], name="sms_strength_unit_day_idx")),
    ]
