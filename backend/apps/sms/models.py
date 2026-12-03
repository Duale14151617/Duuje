import uuid

from django.db import models
from django.db.models import Q


class SmsSender(models.Model):
    """A phone registered to report for a post or unit by SMS (the STR code). Only registered senders may report; the unit comes from this
    record, never from the message, so a sender cannot report for a unit they were not registered for. Switched off, never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone_key = models.CharField(max_length=20)  # digits only, as the gateway sends it
    label = models.CharField(max_length=100, blank=True)  # e.g. "Hill post commander"
    org_unit = models.ForeignKey("organization.OrganizationalUnit", on_delete=models.PROTECT, related_name="+")
    active = models.BooleanField(default=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    switched_off_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "sms_senders"
        ordering = ["org_unit_id", "label"]
        constraints = [models.UniqueConstraint(fields=["phone_key"], condition=Q(active=True), name="sms_one_active_sender_per_phone")]


class SmsMessage(models.Model):
    """Every SMS in or out, for audit and troubleshooting. Bodies are kept for `SMS_RETENTION_DAYS` (default 90), then `purge_sms` removes them."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    direction = models.CharField(max_length=3)  # "in" | "out"
    phone_key = models.CharField(max_length=20)
    body = models.CharField(max_length=480, blank=True)
    command = models.CharField(max_length=8, blank=True)
    status = models.CharField(max_length=10, default="received")  # received, handled, rejected, queued, sent, failed
    note = models.CharField(max_length=200, blank=True)
    provider_ref = models.CharField(max_length=80, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "sms_messages"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone_key", "created_at"], name="sms_msg_phone_time_idx"), models.Index(fields=["created_at"], name="sms_msg_time_idx")]


class SmsStrengthReport(models.Model):
    """A daily strength count received by SMS. UNVERIFIED: it is what the post said, not an attendance record. A newer report from the same
    unit for the same day supersedes the older one (which stays)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_unit = models.ForeignKey("organization.OrganizationalUnit", on_delete=models.PROTECT, related_name="+")
    sender = models.ForeignKey(SmsSender, on_delete=models.PROTECT, related_name="+")
    report_date = models.DateField()
    present = models.PositiveIntegerField()
    absent = models.PositiveIntegerField()
    on_leave = models.PositiveIntegerField()
    received_at = models.DateTimeField(auto_now_add=True)
    superseded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sms_strength_reports"
        ordering = ["-report_date", "-received_at"]
        indexes = [models.Index(fields=["org_unit", "report_date"], name="sms_strength_unit_day_idx")]


class SmsRecall(models.Model):
    """A recall sent from headquarters or a commander to every serving person in a unit who has a phone number on file. Each message carries a
    short code; people answer "HERE <code>". The replies are matched to the number on record, which is a good sign and not proof (SMS sender
    numbers can be faked). Nothing is deleted: a recall is closed when it is over."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    org_unit = models.ForeignKey("organization.OrganizationalUnit", on_delete=models.PROTECT, related_name="+")
    body = models.CharField(max_length=120)
    code = models.CharField(max_length=4)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_reminder_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sms_recalls"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["code", "closed_at"], name="sms_recall_code_idx")]


class SmsRecallRecipient(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recall = models.ForeignKey(SmsRecall, on_delete=models.CASCADE, related_name="recipients")
    personnel = models.ForeignKey("personnel.Personnel", on_delete=models.PROTECT, related_name="+")
    phone_key = models.CharField(max_length=20, blank=True)
    send_status = models.CharField(max_length=10, default="queued")  # queued, sent, failed, no_phone
    sent_at = models.DateTimeField(null=True, blank=True)
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "sms_recall_recipients"
        constraints = [models.UniqueConstraint(fields=["recall", "personnel"], name="sms_recall_one_row_per_person")]
