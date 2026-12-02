"""Notification service: picks the donor's channel/language and records everything.

Every outbound message is also written to the in-app inbox so donors always
have a record, regardless of the channel used to reach them.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings

from .channels.base import NotificationChannel, OutboundMessage, RelayProvider
from .channels.mock import InAppChannel, MockRelayProvider, MockSMSChannel, MockVoiceChannel
from .channels.scripts import sms_text
from .models import Notification

_REGISTRY: dict[str, dict[str, type]] = {
    "SMS": {"mock": MockSMSChannel},
    "VOICE": {"mock": MockVoiceChannel},
    "RELAY": {"mock": MockRelayProvider},
}


def get_channel(code: str) -> NotificationChannel:
    if code == "APP":
        return InAppChannel()
    provider = settings.NOTIFICATION_PROVIDERS.get(code, "mock")
    return _REGISTRY[code].get(provider, _REGISTRY[code]["mock"])()


def get_relay() -> RelayProvider:
    provider = settings.NOTIFICATION_PROVIDERS.get("RELAY", "mock")
    return _REGISTRY["RELAY"].get(provider, MockRelayProvider)()


def _send(donor, kind: str, title: str, ctx: dict, now: datetime, match=None, channel: str | None = None) -> Notification:
    channel = channel or donor.preferred_channel
    lang = donor.preferred_language
    body = sms_text(kind, lang, ctx)
    msg = OutboundMessage(
        to_user_id=donor.user_id, to_phone=donor.user.phone, language=lang, title=title, body=body,
        kind=kind, match_id=getattr(match, "id", None), context=ctx,
    )
    result = get_channel(channel).send(msg, now)
    return Notification.objects.create(
        user_id=donor.user_id, match=match, channel=channel, kind=kind, language=lang, title=title, body=body,
        script=result.script, status=Notification.Status.SENT if result.ok else Notification.Status.FAILED, created_at=now,
    )


def _ctx(match, probability: float | None = None) -> dict:
    req = match.request
    return {
        "hospital": req.hospital.name,
        "group": "Bombay (Oh)" if req.blood_group_needed == "BOMBAY" else req.blood_group_needed,
        "component": req.component,
        "eta": int(round(match.eta_minutes)),
        "probability": probability if probability is not None else match.show_up_probability,
    }


def notify_request(match, now: datetime) -> Notification:
    """Page a donor for a verified request through their preferred channel."""
    req = match.request
    title = f"Verified request: {_ctx(match)['group']} {req.get_component_display().lower()} at {req.hospital.name}"
    return _send(match.donor, "REQUEST", title, _ctx(match), now, match=match)


def notify_stand_down(match, now: datetime) -> Notification:
    title = f"Stand down, thank you: request at {match.request.hospital.name} is filled"
    return _send(match.donor, "STAND_DOWN", title, _ctx(match), now, match=match)


def notify_pre_alert(donor, group: str, component: str, now: datetime) -> Notification:
    ctx = {"hospital": "", "group": group, "component": component, "eta": ""}
    # Pre-alerts are low priority: never place a voice call for them.
    channel = "SMS" if donor.preferred_channel == "VOICE" else donor.preferred_channel
    return _send(donor, "PRE_ALERT", f"Heads-up: {group} demand expected to rise", ctx, now, channel=channel)


def open_relay(match, now: datetime):
    """Create a masked-number relay for an accepted donor. Real numbers are never exposed."""
    from apps.matching.models import RelaySession

    hospital_phone = "+918000000000"
    number = get_relay().create_session(match.donor.user.phone, hospital_phone, ttl_minutes=180)
    session, _ = RelaySession.objects.update_or_create(
        match=match, defaults={"masked_number": number, "expires_at": now + timedelta(hours=3)}
    )
    return session
