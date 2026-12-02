"""Delete location trails and contact relays of requests closed more than 24 h ago.

Schedule it hourly, e.g. cron:  0 * * * *  python manage.py purge_closed_data
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.matching.privacy import purge_closed_requests


class Command(BaseCommand):
    help = "Purge location trails and masked-relay data of requests closed more than PURGE_AFTER_HOURS ago."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--hours", type=float, default=None, help="Override the retention window (hours).")

    def handle(self, *args, hours: float | None, **opts) -> None:
        t = purge_closed_requests(timezone.now(), hours)
        self.stdout.write(self.style.SUCCESS(
            f"Purged {t['requests']} request(s): {t['pings']} location points, {t['relays']} relay sessions deleted."
        ))
