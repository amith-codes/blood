"""Request creation and OTP verification (fraud protection).

A request is created in PENDING_VERIFICATION. A 6-digit OTP is "sent" to the
hospital's registered number (mock: logged, and shown in the UI in demo
mode). Only after the correct OTP is entered, and only if the hospital is
verified, does the orchestrator activate it and start paging.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password

from apps.matching import orchestrator

from .models import BloodRequest, EventLog

log = logging.getLogger("bloodbridge")
MAX_ATTEMPTS = 5


def issue_otp(req: BloodRequest, now: datetime) -> str:
    """Generate, store (hashed) and 'send' a fresh OTP. Returns the plain code for the mock channel."""
    code = f"{secrets.randbelow(1_000_000):06d}"
    req.otp_hash = make_password(code)
    req.otp_expires_at = now + timedelta(minutes=settings.MATCHING["OTP_TTL_MINUTES"])
    req.save(update_fields=["otp_hash", "otp_expires_at"])
    log.info("[mock-otp] request #%s hospital=%s code=%s", req.pk, req.hospital.registration_id, code)
    orchestrator.log_event(req, now, f"OTP sent to the registered number of {req.hospital.name}", EventLog.Type.VERIFY)
    return code


def verify_otp(req: BloodRequest, code: str, now: datetime, attempts: int) -> tuple[bool, str]:
    """Check the OTP and activate the request. Returns (ok, message)."""
    if req.status != BloodRequest.Status.PENDING_VERIFICATION:
        return False, "This request has already been processed."
    if attempts >= MAX_ATTEMPTS:
        orchestrator.log_event(req, now, "Too many incorrect OTP attempts; request locked", EventLog.Type.FRAUD)
        return False, "Too many attempts. Request a new code."
    if not req.otp_expires_at or now > req.otp_expires_at:
        return False, "This code has expired. Request a new one."
    if not check_password((code or "").strip(), req.otp_hash):
        orchestrator.log_event(req, now, "Incorrect OTP entered", EventLog.Type.FRAUD)
        return False, "That code is incorrect."
    req.verified_via_otp = True
    req.otp_hash = ""
    req.save(update_fields=["verified_via_otp", "otp_hash"])
    if not orchestrator.activate(req, now):
        return False, f"{req.hospital.name} is not a verified hospital, so this request cannot be activated. Contact your administrator."
    return True, "Verified. Matching donors are being paged now."
