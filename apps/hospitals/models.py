"""Hospitals and blood banks."""
from __future__ import annotations

from django.db import models


class Hospital(models.Model):
    name = models.CharField(max_length=120)
    area_name = models.CharField(max_length=80, blank=True)
    lat = models.FloatField()
    lng = models.FloatField()
    registration_id = models.CharField(max_length=40, unique=True)
    is_verified = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.name
