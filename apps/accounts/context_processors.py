"""Template context available on every page."""
from __future__ import annotations

from django.conf import settings
from django.http import HttpRequest


def app_context(request: HttpRequest) -> dict:
    return {"DEMO_MODE": settings.DEMO_MODE}
