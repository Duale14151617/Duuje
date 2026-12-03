import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q


class Course(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=48, unique=True)
    name_en = models.CharField(max_length=150)
    name_so = models.CharField(max_length=150, blank=True)
    duration_days = models.PositiveSmallIntegerField(null=True, blank=True)
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "training_courses"
        ordering = ["code"]


class TrainingRecord(models.Model):
    class Status(models.TextChoices):
        ENROLLED = "enrolled"
        IN_PROGRESS = "in_progress"
        COMPLETED = "completed"
        FAILED = "failed"
        WITHDRAWN = "withdrawn"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    personnel = models.ForeignKey("personnel.Personnel", on_delete=models.PROTECT, related_name="+")
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="records")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ENROLLED, db_index=True)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_by_username = models.CharField(max_length=150, blank=True)
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "training_records"
        ordering = ["-start_date", "id"]
        constraints = [
            models.UniqueConstraint(fields=["personnel", "course", "start_date"], name="training_record_unique"),
            models.CheckConstraint(condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")), name="training_dates_valid"),
            models.CheckConstraint(
                condition=(Q(status="completed", completed_on__isnull=False) | (~Q(status="completed") & Q(completed_on__isnull=True))),
                name="training_completed_has_date"),
        ]


class Qualification(models.Model):
    """A qualification that can lapse (first aid, annual weapons qualification, a medical clearance, a certificate). Headquarters' catalogue:
    nothing is seeded. `valid_months` is the usual validity (0 = no default expiry). `required` means every serving person in scope is expected
    to hold it, so a person without a live record shows as missing. Switched off, never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=30, unique=True)
    name_en = models.CharField(max_length=120)
    name_so = models.CharField(max_length=120, blank=True)
    valid_months = models.PositiveSmallIntegerField(default=0)
    required = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "training_qualifications"
        ordering = ["code"]
        constraints = [models.CheckConstraint(condition=Q(valid_months__lte=120), name="qual_valid_months_range")]


class PersonQualification(models.Model):
    """One person's live record for one qualification. Renewing edits it (the audit log keeps each change); revoking closes it with a reason."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    personnel = models.ForeignKey("personnel.Personnel", on_delete=models.PROTECT, related_name="qualifications")
    qualification = models.ForeignKey(Qualification, on_delete=models.PROTECT, related_name="holders")
    awarded_on = models.DateField()
    expires_on = models.DateField(null=True, blank=True)
    ref = models.CharField(max_length=80, blank=True)
    note = models.CharField(max_length=300, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_reason = models.CharField(max_length=300, blank=True)
    created_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "training_person_qualifications"
        ordering = ["personnel_id", "qualification_id"]
        constraints = [
            models.UniqueConstraint(fields=["personnel", "qualification"], condition=Q(revoked_at__isnull=True), name="personqual_one_live"),
            models.CheckConstraint(condition=Q(expires_on__isnull=True) | Q(expires_on__gte=F("awarded_on")), name="personqual_dates_ordered"),
        ]
