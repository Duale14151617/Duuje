"""Check every active convoy now: open alerts for vehicles that have fallen behind, stopped or gone silent, and close the ones that cleared.
Run it every few minutes from the outside scheduler (the same timer that calls schedules/run-due/ already does this)."""
from django.core.management.base import BaseCommand

from apps.vehicles import convoys


class Command(BaseCommand):
    help = "Check all active convoys."

    def handle(self, *args, **options):
        r = convoys.check_all()
        self.stdout.write(f"Checked {r['convoys']} convoy(s); opened {r['alerts_opened']} alert(s).")
