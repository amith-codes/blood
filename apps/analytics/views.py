"""Analytics and shortage forecast pages."""
from __future__ import annotations

from datetime import date

from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import staff_required
from apps.requests.models import Component

from . import services


@staff_required
def analytics(request: HttpRequest) -> HttpResponse:
    ctx = services.analytics_context()
    ctx["nav"] = "analytics"
    return render(request, "analytics/analytics.html", ctx)


@staff_required
def forecast(request: HttpRequest) -> HttpResponse:
    component = request.GET.get("component", "PLATELETS")
    if component not in Component.values:
        component = "PLATELETS"
    # "Season preview" lets the demo show the dengue-season platelet spike at any time of year.
    preview = request.GET.get("as_of") == "dengue"
    today = timezone.localdate()
    as_of = date(today.year if today.month > 8 else today.year - 1, 8, 20) if preview else None
    ctx = services.forecast_context(component, as_of)
    ctx.update({"nav": "forecast", "component": component, "components": Component.choices, "preview": preview, "as_of": as_of or today})
    return render(request, "analytics/forecast.html", ctx)


@staff_required
@require_POST
def pre_alert(request: HttpRequest) -> HttpResponse:
    group, component = request.POST.get("group", ""), request.POST.get("component", "PLATELETS")
    n = services.send_pre_alert(group, component)
    if n:
        messages.success(request, f"Pre-alert sent to {n} eligible {group} donors in their preferred language.")
    else:
        messages.success(request, f"No new {group} donors to pre-alert (everyone eligible was alerted in the last 7 days).")
    return redirect(f"/insights/forecast/?component={component}")
