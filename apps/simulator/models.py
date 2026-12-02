"""State for the judge-facing emergency simulation."""
from __future__ import annotations

from django.db import models


class SimulationRun(models.Model):
    class State(models.TextChoices):
        RUNNING = "RUNNING", "Running"
        PAUSED = "PAUSED", "Paused"
        DONE = "DONE", "Done"

    request = models.OneToOneField("requests.BloodRequest", on_delete=models.CASCADE, related_name="simulation")
    speed = models.PositiveSmallIntegerField(default=5)
    state = models.CharField(max_length=8, choices=State.choices, default=State.RUNNING)
    # Simulated clock origin and seconds elapsed on it.
    sim_origin = models.DateTimeField()
    sim_elapsed_s = models.FloatField(default=0.0)
    last_real_tick = models.DateTimeField()
    seed = models.IntegerField(default=42)
    baseline = models.JSONField(default=dict, blank=True)
    results = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
