"""Donor registration, self-check, profile, inbox and QR pass."""
from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import donor_required
from apps.hospitals.services import clock_for
from apps.matching import orchestrator
from apps.matching.models import DonorMatch
from apps.simulator.city import AREAS

from . import services
from .forms import AVAILABILITY_PRESETS, DonorProfileForm, DonorRegistrationForm, HealthFieldsMixin, match_preset


def register(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated and hasattr(request.user, "donor"):
        return redirect("donors:inbox")
    form = DonorRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        donor = services.register_donor(form.cleaned_data)
        login(request, donor.user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Welcome, {donor.user.first_name}. You're registered as {donor.public_label}. We'll only contact you for verified requests you match.")
        return redirect("donors:inbox")
    return render(request, "donors/register.html", {
        "form": form, "areas": [{"name": a[0], "lat": a[1], "lng": a[2]} for a in sorted(AREAS)],
        "initial_step": 1 if not form.errors else _first_error_step(form),
    })


def _first_error_step(form) -> int:
    steps = {1: {"first_name", "last_name", "username", "phone", "password"},
             2: {"blood_group", "rh", "dob", "sex", "weight_kg", "last_donation_date", "deferrals"},
             3: {"area", "preferred_language", "preferred_channel", "availability"}}
    for step, fields in steps.items():
        if fields & set(form.errors):
            return step
    return 4


@require_POST
def self_check(request: HttpRequest) -> HttpResponse:
    """HTMX: instant eligibility feedback from step 2 of registration."""
    form = HealthFieldsMixin(request.POST)
    needed = {"dob", "weight_kg", "sex"}
    if not form.is_valid() and needed & set(form.errors):
        return render(request, "donors/partials/self_check.html", {"incomplete": True})
    result = services.self_check(form.cleaned_data)
    return render(request, "donors/partials/self_check.html", {"result": result})


DISMISSED_KEY = "dismissed_requests"


def _dismissed(request: HttpRequest) -> set[int]:
    return set(request.session.get(DISMISSED_KEY, []))


@donor_required
def inbox(request: HttpRequest) -> HttpResponse:
    ctx = services.inbox(request.user.donor, _dismissed(request))
    ctx["em_count"] = len(ctx["pending"]) + len(ctx["nearby"])
    ctx["nav"] = "inbox"
    ctx["donor"] = request.user.donor
    if request.headers.get("HX-Request"):
        return render(request, "donors/partials/inbox_live.html", ctx)
    return render(request, "donors/inbox.html", ctx)


@donor_required
@require_POST
def respond(request: HttpRequest, pk: int) -> HttpResponse:
    m = get_object_or_404(DonorMatch.objects.select_related("request__hospital"), pk=pk, donor=request.user.donor)
    accept = request.POST.get("answer") == "yes"
    status = orchestrator.record_response(m, accept, clock_for(m.request))
    if status in (DonorMatch.Status.ACCEPTED, DonorMatch.Status.EN_ROUTE):
        messages.success(request, "Thank you. Your pass is ready. Show it at the blood bank.")
        return redirect("donors:pass", pk=m.pk)
    if status == DonorMatch.Status.STOOD_DOWN:
        messages.success(request, "Good news: this request was just filled. Thank you for being ready to help.")
    elif not accept:
        messages.success(request, "No problem. Thanks for letting us know quickly; it helps us page someone else.")
    return redirect("donors:inbox")


@donor_required
@require_POST
def volunteer(request: HttpRequest, request_pk: int) -> HttpResponse:
    """'I'm available' on an open request the donor wasn't paged for."""
    from apps.requests.models import BloodRequest

    req = get_object_or_404(BloodRequest, pk=request_pk)
    if request.POST.get("answer") != "yes":
        request.session[DISMISSED_KEY] = list(_dismissed(request) | {req.pk})
        messages.success(request, "No problem. We've hidden that request.")
        return redirect("donors:inbox")
    m = orchestrator.volunteer(req, request.user.donor, clock_for(req))
    if m is None:
        messages.error(request, "This request was just filled or closed. Thank you for offering to help.")
        return redirect("donors:inbox")
    messages.success(request, f"Thank you. {req.hospital.name} can see you're coming. Show this pass when you arrive.")
    return redirect("donors:pass", pk=m.pk)


def _own_match(request: HttpRequest, pk: int) -> DonorMatch:
    return get_object_or_404(DonorMatch.objects.select_related("request__hospital", "donor__user"), pk=pk, donor=request.user.donor)


@donor_required
@require_POST
def trip_update(request: HttpRequest, pk: int) -> HttpResponse:
    """Donor taps 'I'm on my way', 'I've arrived' or 'I can't make it'."""
    m = _own_match(request, pk)
    now = clock_for(m.request)
    action = request.POST.get("action")
    if action == "on_my_way":
        orchestrator.mark_en_route(m, now)
        messages.success(request, "Safe travels. The hospital can see you're on the way.")
    elif action == "arrived":
        orchestrator.record_arrival(m, now)
        messages.success(request, "Thanks for coming. Show your QR pass at the blood bank desk.")
    elif action == "withdraw":
        orchestrator.withdraw(m, now)
        messages.success(request, "Thanks for letting us know. We'll find another donor.")
        return redirect("donors:inbox")
    return redirect("donors:pass", pk=m.pk)


@donor_required
def pass_live(request: HttpRequest, pk: int) -> HttpResponse:
    """HTMX: refresh the status block on the pass page."""
    from apps.matching import tracking

    m = _own_match(request, pk)
    tracking.refresh_positions(m.request, clock_for(m.request))
    m.refresh_from_db()
    return render(request, "donors/partials/pass_status.html", {"m": m, **_pass_extra(m)})


@donor_required
def pass_map(request: HttpRequest, pk: int):
    from django.http import JsonResponse

    from apps.matching import tracking

    m = _own_match(request, pk)
    tracking.refresh_positions(m.request, clock_for(m.request))
    m.refresh_from_db()
    return JsonResponse(services.pass_map_payload(m))


def _pass_extra(m: DonorMatch) -> dict:
    from apps.matching import tracking

    steps = {DonorMatch.Status.ACCEPTED: 1, DonorMatch.Status.EN_ROUTE: 2, DonorMatch.Status.ARRIVED: 3,
             DonorMatch.Status.DONATED: 4, DonorMatch.Status.DEFERRED_AT_SCREENING: 4}
    return {"step": steps.get(m.status, 0), "eta_left": tracking.eta_remaining(m, clock_for(m.request))}


@donor_required
def donor_pass(request: HttpRequest, pk: int) -> HttpResponse:
    m = get_object_or_404(DonorMatch.objects.select_related("request__hospital", "donor"), pk=pk, donor=request.user.donor)
    if not (m.is_committed or m.status == DonorMatch.Status.DEFERRED_AT_SCREENING):
        return redirect("donors:inbox")
    return render(request, "donors/pass.html", {
        "m": m, "qr": services.qr_data_uri(m.qr_token), "directions": services.directions_url(m),
        "relay": getattr(m, "relay", None) if hasattr(m, "relay") else None, "nav": "inbox", **_pass_extra(m),
    })


@donor_required
def profile(request: HttpRequest) -> HttpResponse:
    donor = request.user.donor
    form = DonorProfileForm(request.POST or None, instance=donor, initial={"availability": match_preset(donor.availability_windows)})
    if request.method == "POST" and form.is_valid():
        d = form.save(commit=False)
        d.availability_windows = AVAILABILITY_PRESETS[form.cleaned_data["availability"]][1]
        d.save()
        if form.cleaned_data.get("add_deferral"):
            services.add_deferrals(d, [form.cleaned_data["add_deferral"]])
        messages.success(request, "Profile updated.")
        return redirect("donors:profile")
    from django.utils import timezone

    return render(request, "donors/profile.html", {
        "form": form, "donor": donor, "nav": "profile",
        "deferrals": donor.deferrals.filter(until_date__gte=timezone.localdate()).order_by("until_date"),
        "check": services.eligibility.evaluate(donor, "WHOLE_BLOOD", timezone.now()),
    })
