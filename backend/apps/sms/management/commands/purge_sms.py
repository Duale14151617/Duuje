"""Delete SMS log rows older than SMS_RETENTION_DAYS (default 90, minimum 7). Strength reports and senders are kept."""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.sms.models import SmsMessage


class Command(BaseCommand):
    help = "Remove old SMS log rows."

    def handle(self, *args, **options):
        days = max(7, int(getattr(settings, "SMS_RETENTION_DAYS", 90)))
        n, _ = SmsMessage.objects.filter(created_at__lt=timezone.now() - timedelta(days=days)).delete()
        self.stdout.write(f"Removed {n} message(s) older than {days} days.")
