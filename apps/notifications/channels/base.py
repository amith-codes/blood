"""Provider-agnostic notification interfaces.

Each concrete channel (in-app, SMS, voice, masked relay) implements one of
these small interfaces. Swap a mock for a real provider (Twilio, Exotel...) by
writing a new class and pointing ``settings.NOTIFICATION_PROVIDERS`` at it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class OutboundMessage:
    to_user_id: int
    to_phone: str
    language: str
    title: str
    body: str
    kind: str
    match_id: int | None = None
    # Extra fields voice channels use to build a script.
    context: dict = field(default_factory=dict)


@dataclass
class DeliveryResult:
    ok: bool
    provider: str
    provider_ref: str = ""
    script: str = ""
    simulated_reply: str | None = None  # e.g. "1" (yes) / "2" (no) for IVR
    error: str = ""


class NotificationChannel(ABC):
    code: str = ""

    @abstractmethod
    def send(self, message: OutboundMessage, now: datetime) -> DeliveryResult:
        """Deliver ``message``. Must not raise for ordinary delivery failures."""


class RelayProvider(ABC):
    """Masked-number relay so neither party sees the other's real number."""

    @abstractmethod
    def create_session(self, donor_phone: str, hospital_phone: str, ttl_minutes: int) -> str:
        """Return the masked number both parties dial."""
