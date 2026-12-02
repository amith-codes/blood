"""Mock providers: they log to the console and the Notification table instead of sending."""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime

from .base import DeliveryResult, NotificationChannel, OutboundMessage, RelayProvider
from .scripts import voice_script

log = logging.getLogger("bloodbridge")


def _mask(phone: str) -> str:
    return f"{phone[:3]}******{phone[-2:]}" if len(phone) > 5 else "***"


class InAppChannel(NotificationChannel):
    code = "APP"

    def send(self, message: OutboundMessage, now: datetime) -> DeliveryResult:
        # The Notification row written by the service *is* the inbox entry.
        return DeliveryResult(ok=True, provider="inapp")


class MockSMSChannel(NotificationChannel):
    code = "SMS"

    def send(self, message: OutboundMessage, now: datetime) -> DeliveryResult:
        ref = hashlib.sha1(f"{message.to_user_id}{now.isoformat()}{message.title}".encode()).hexdigest()[:10]
        log.info("[mock-sms] to=%s lang=%s ref=%s :: %s", _mask(message.to_phone), message.language, ref, message.body[:120])
        return DeliveryResult(ok=True, provider="mock-sms", provider_ref=ref)


class MockVoiceChannel(NotificationChannel):
    """Generates the IVR script in the donor's language and simulates a keypress."""

    code = "VOICE"

    def send(self, message: OutboundMessage, now: datetime) -> DeliveryResult:
        script = voice_script(message.kind, message.language, message.context)
        ref = hashlib.sha1(f"voice{message.to_user_id}{now.isoformat()}".encode()).hexdigest()[:10]
        # Deterministic simulated reply based on the predicted probability.
        p = float(message.context.get("probability", 0.5))
        roll = int(ref[:4], 16) / 0xFFFF
        reply = None if message.kind != "REQUEST" else ("1" if roll < p else "2")
        log.info("[mock-voice] to=%s lang=%s ref=%s reply=%s", _mask(message.to_phone), message.language, ref, reply)
        return DeliveryResult(ok=True, provider="mock-voice", provider_ref=ref, script=script, simulated_reply=reply)


class MockRelayProvider(RelayProvider):
    def create_session(self, donor_phone: str, hospital_phone: str, ttl_minutes: int) -> str:
        digest = int(hashlib.sha1(f"{donor_phone}{hospital_phone}".encode()).hexdigest()[:8], 16)
        return f"+91 80 4{digest % 1000:03d} {digest // 1000 % 10000:04d}"
