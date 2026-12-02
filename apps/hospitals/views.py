"""Hospital console, demo mode, simulation controls, QR scan and screening."""
from __future__ import annotations

from django.contrib import messages
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.decorators import staff_required
from apps.matching import eligibility, orchestrator
from apps.matching.models import DonorMatch, ScreeningRecord
from apps.requests.models import BloodRequest
from apps.simulator import engine

from . import services
from .models import Hospital

S = DonorMatch.Status


@staff_required
def console(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    reqs = services.visible_requests(request.user)
    if pk is None:
        current = reqs.filter(status__in=["ACTIVE", "PENDING_VERIFICATION"]).first() or reqs.first()
        if current:
            return redirect("hospitals:console_request", pk=current.pk)
        req = None
    else:
        req = services.get_request_for(request.user, pk)
    ctx = {
        "nav": "console",
        "requests": reqs[:12],
        "hospitals": Hospital.objects.filter(is_verified=True).order_by("name"),
        "default_hospital": request.user.hospital_id,
    }
    if req:
        now = services.advance(req)
        ctx["snap"] = services.console_snapshot(req, now)
    return render(request, "hospitals/console.html", ctx)


@staff_required
def console_live(request: HttpRequest, pk: int) -> HttpResponse:
    """HTMX poll target (every 2 s): advances the clock and re-renders all live panels."""
    req = services.get_request_for(request.user, pk)
    now = services.advance(req)
    return render(request, "hospitals/partials/live.html", {"snap": services.console_snapshot(req, now)})


@staff_required
def map_data(request: HttpRequest, pk: int) -> JsonResponse:
    req = services.get_request_for(request.user, pk)
    return JsonResponse(services.map_payload(req))


@staff_required
def demo_mode(request: HttpRequest, pk: int) -> HttpResponse:
    req = services.get_request_for(request.user, pk)
    now = services.advance(req)
    return render(request, "hospitals/demo.html", {"snap": services.console_snapshot(req, now)})


@staff_required
def demo_live(request: HttpRequest, pk: int) -> HttpResponse:
    req = services.get_request_for(request.user, pk)
    now = services.advance(req)
    return render(request, "hospitals/partials/demo_live.html", {"snap": services.console_snapshot(req, now)})


@staff_required
@require_POST
def widen(request: HttpRequest, pk: int) -> HttpResponse:
    req = services.get_request_for(request.user, pk)
    now = services.clock_for(req)
    if req.status != BloodRequest.Status.ACTIVE:
        messages.error(request, "Only active requests can be widened.")
    elif orchestrator.widen_radius(req, now):
        orchestrator.evaluate(req, now, force=True)
        messages.success(request, f"Search radius widened to {req.search_radius_km:.0f} km.")
    else:
        messages.error(request, "Already at the maximum search radius.")
    return redirect("hospitals:console_request", pk=pk)


@staff_required
@require_POST
def close(request: HttpRequest, pk: int) -> HttpResponse:
    req = services.get_request_for(request.user, pk)
    orchestrator.close(req, services.clock_for(req), by=request.user.get_username())
    run = services.get_run(req)
    if run and run.state != run.State.DONE:
        run.state = run.State.DONE
        run.results = engine.results(run)
        run.save(update_fields=["state", "results"])
    messages.success(request, "Request closed. Donors still awaiting were stood down.")
    return redirect("hospitals:console_request", pk=pk)


@staff_required
@require_POST
def simulate(request: HttpRequest) -> HttpResponse:
    hospital = get_object_or_404(Hospital, pk=request.POST.get("hospital") or request.user.hospital_id, is_verified=True)
    speed = int(request.POST.get("speed", 5))
    run = engine.start(hospital, speed=speed if speed in (1, 5, 20) else 5, user=request.user)
    messages.success(request, f"Emergency simulation started at {hospital.name}: O− red cells × 4, critical.")
    return redirect("hospitals:console_request", pk=run.request_id)


@staff_required
@require_POST
def sim_speed(request: HttpRequest, pk: int) -> HttpResponse:
    req = services.get_request_for(request.user, pk)
    run = services.get_run(req)
    if run:
        engine.set_speed(run, int(request.POST.get("speed", 5)))
    if request.headers.get("HX-Request"):
        return render(request, "hospitals/partials/speed.html", {"snap": services.console_snapshot(req)})
    return redirect("hospitals:console_request", pk=pk)


# --------------------------------------------------------------------------- QR scan & screening


@staff_required
def scan(request: HttpRequest) -> HttpResponse:
    return render(request, "hospitals/scan.html", {"nav": "scan"})


def _match_for_staff(request: HttpRequest, token: str) -> DonorMatch | None:
    m = DonorMatch.objects.select_related("donor", "request__hospital", "wave").filter(qr_token=token.strip()).first()
    if m is None:
        return None
    user = request.user
    if user.role == user.Role.ADMIN or user.is_superuser or m.request.is_simulation or m.request.hospital_id == user.hospital_id:
        return m
    return None


@staff_required
def scan_lookup(request: HttpRequest) -> HttpResponse:
    token = (request.GET.get("token") or "").strip()
    if "/" in token:  # accept a scanned URL as well as a bare token
        token = token.rstrip("/").rsplit("/", 1)[-1]
    m = _match_for_staff(request, token) if token else None
    ctx = {"m": m, "token": token}
    if m:
        now = timezone.now()
        ctx["prescreen"] = eligibility.evaluate(m.donor, m.request.component, now, skip=["fatigue"])
        ctx["screened"] = getattr(m, "screening", None) if hasattr(m, "screening") else None
        ctx["can_screen"] = m.status in (S.ACCEPTED, S.EN_ROUTE, S.ARRIVED)
    return render(request, "hospitals/partials/scan_result.html", ctx)


@staff_required
@require_POST
def record_screening(request: HttpRequest, token: str) -> HttpResponse:
    m = _match_for_staff(request, token)
    if m is None:
        messages.error(request, "Pass not found for your hospital.")
        return redirect("hospitals:scan")
    outcome = request.POST.get("outcome")
    if outcome not in (ScreeningRecord.Outcome.DONATED, ScreeningRecord.Outcome.DEFERRED):
        messages.error(request, "Choose an outcome.")
        return redirect("hospitals:scan")
    now = services.clock_for(m.request)
    if m.status in (S.ACCEPTED, S.EN_ROUTE):
        orchestrator.record_arrival(m, now)
        m.refresh_from_db()
    orchestrator.record_screening(m, outcome, now, staff=request.user, notes=request.POST.get("notes", "")[:500])
    label = "Donation recorded" if outcome == "DONATED" else "Deferral recorded"
    messages.success(request, f"{label} for {m.donor.public_label}. Thank you.")
    return redirect("hospitals:scan")
