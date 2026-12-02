"""Create a blood request and verify it with an OTP."""
from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from apps.accounts.decorators import staff_required
from apps.hospitals.services import get_request_for

from . import services
from .forms import BloodRequestForm
from .models import BloodRequest


@staff_required
def new_request(request: HttpRequest) -> HttpResponse:
    user = request.user
    initial = {"hospital": user.hospital_id}
    form = BloodRequestForm(request.POST or None, initial=initial)
    if user.role != user.Role.ADMIN and not user.is_superuser and user.hospital_id:
        form.fields["hospital"].queryset = form.fields["hospital"].queryset.filter(pk=user.hospital_id)
    if request.method == "POST" and form.is_valid():
        now = timezone.now()
        d = form.cleaned_data
        req = BloodRequest.objects.create(
            hospital=d["hospital"], created_by=user, blood_group_needed=d["blood_group_needed"], component=d["component"],
            units_needed=d["units_needed"], urgency=d["urgency"], deadline=now + timedelta(minutes=d["deadline_minutes"]),
        )
        code = services.issue_otp(req, now)
        request.session[f"otp_attempts_{req.pk}"] = 0
        if settings.DEMO_MODE:
            request.session[f"otp_demo_{req.pk}"] = code
        return redirect("requests:verify", pk=req.pk)
    return render(request, "requests/new.html", {"form": form, "nav": "new"})


@staff_required
def verify(request: HttpRequest, pk: int) -> HttpResponse:
    req = get_request_for(request.user, pk)
    key = f"otp_attempts_{req.pk}"
    if req.status != BloodRequest.Status.PENDING_VERIFICATION:
        return redirect("hospitals:console_request", pk=req.pk)
    error = ""
    if request.method == "POST":
        now = timezone.now()
        if "resend" in request.POST:
            code = services.issue_otp(req, now)
            request.session[key] = 0
            if settings.DEMO_MODE:
                request.session[f"otp_demo_{req.pk}"] = code
            messages.success(request, "A new code has been sent.")
            return redirect("requests:verify", pk=req.pk)
        attempts = request.session.get(key, 0)
        ok, msg = services.verify_otp(req, request.POST.get("otp", ""), now, attempts)
        if ok:
            request.session.pop(f"otp_demo_{req.pk}", None)
            messages.success(request, msg)
            return redirect("hospitals:console_request", pk=req.pk)
        request.session[key] = attempts + 1
        error = msg
    return render(request, "requests/verify.html", {
        "req": req, "error": error, "nav": "new",
        "demo_code": request.session.get(f"otp_demo_{req.pk}") if settings.DEMO_MODE else None,
    })
