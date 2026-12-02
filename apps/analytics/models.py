"""Synthetic historical demand used by the shortage forecast."""
from __future__ import annotations

from django.db import models


class HistoricalDemand(models.Model):
    date = models.DateField(db_index=True)
    blood_group = models.CharField(max_length=6)
    component = models.CharField(max_length=12)
    units = models.PositiveIntegerField()

    class Meta:
        ordering = ["date"]
        unique_together = [("date", "blood_group", "component")]
