"""Background loop that re-evaluates active requests when no console is open.

The console's 2-second poll already advances requests; this command is for
headless deployments:  python manage.py run_orchestrator --interval 15
"""
from __future__ import annotations

import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.matching import orchestrator
from apps.requests.models import BloodRequest
from apps.simulator import engine
from apps.simulator.models import SimulationRun


class Command(BaseCommand):
    help = "Periodically re-evaluate active requests and advance running simulations."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--interval", type=float, default=15.0)
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, interval: float, once: bool, **opts) -> None:
        while True:
            n = 0
            for req in BloodRequest.objects.filter(status=BloodRequest.Status.ACTIVE, is_simulation=False):
                orchestrator.evaluate(req, timezone.now())
                n += 1
            for run in SimulationRun.objects.filter(state=SimulationRun.State.RUNNING):
                engine.tick(run)
            self.stdout.write(f"[{timezone.localtime():%H:%M:%S}] evaluated {n} active request(s)")
            if once:
                return
            time.sleep(interval)
