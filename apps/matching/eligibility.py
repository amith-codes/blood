"""Donor pre-screening rules engine.

IMPORTANT: this is *pre-screening only*. It filters out donors who are
obviously ineligible so we don't waste their time or the hospital's. The
final decision on donation suitability is always made by authorised medical
staff at the donation site (see apps.hospitals screening flow).

Each rule is a small function returning a ``RuleResult`` with a
human-readable reason, so the UI can explain exactly why someone is or is
not being paged. Thresholds come from ``settings.ELIGIBILITY_RULES``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Callable, Iterable, Protocol

from django.conf import settings


class DonorLike(Protocol):
    """Duck type so the engine works with model instances and plain objects (tests)."""

    dob: date
    weight_kg: float
    sex: str
    last_donation_date: date | None
    last_paged_at: datetime | None
    consent_given: bool
    is_active: bool


@dataclass(frozen=True)
class RuleResult:
    rule: str
    passed: bool
    reason: str
    # Multiplier in (0, 1] expressing how sure we are; 1.0 = no doubt.
    confidence: float = 1.0


@dataclass
class EligibilityResult:
    results: list[RuleResult] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return all(r.passed for r in self.results)

    @property
    def confidence(self) -> float:
        """Product of rule confidences, 0 if any rule failed."""
        if not self.eligible:
            return 0.0
        c = 1.0
        for r in self.results:
            c *= r.confidence
        return round(c, 4)

    @property
    def failures(self) -> list[RuleResult]:
        return [r for r in self.results if not r.passed]

    @property
    def summary(self) -> str:
        if self.eligible:
            return "Passes pre-screening. Final suitability is decided by medical staff."
        return "; ".join(r.reason for r in self.failures)


@dataclass(frozen=True)
class Context:
    """Everything a rule may need besides the donor."""

    component: str
    now: datetime
    rules: dict[str, Any]
    active_deferrals: tuple[tuple[str, date], ...] = ()

    @property
    def today(self) -> date:
        return self.now.date()


def _age(dob: date, on: date) -> int:
    years = on.year - dob.year
    if (on.month, on.day) < (dob.month, dob.day):
        years -= 1
    return years


# --------------------------------------------------------------------------- rules


def rule_active(d: DonorLike, ctx: Context) -> RuleResult:
    if not d.is_active:
        return RuleResult("active", False, "Donor has paused their availability")
    return RuleResult("active", True, "Profile active")


def rule_consent(d: DonorLike, ctx: Context) -> RuleResult:
    if ctx.rules.get("REQUIRE_CONSENT", True) and not d.consent_given:
        return RuleResult("consent", False, "Consent to be contacted has not been given")
    return RuleResult("consent", True, "Consent on file")


def rule_age(d: DonorLike, ctx: Context) -> RuleResult:
    lo, hi = ctx.rules["MIN_AGE"], ctx.rules["MAX_AGE"]
    age = _age(d.dob, ctx.today)
    if age < lo:
        return RuleResult("age", False, f"Age {age} is below the minimum of {lo}")
    if age > hi:
        return RuleResult("age", False, f"Age {age} is above the maximum of {hi}")
    # Donors near the upper limit are more often deferred at screening.
    conf = 0.93 if age >= hi - 5 else 1.0
    return RuleResult("age", True, f"Age {age} within {lo}–{hi}", conf)


def rule_weight(d: DonorLike, ctx: Context) -> RuleResult:
    mn = ctx.rules["MIN_WEIGHT_KG"]
    if d.weight_kg < mn:
        return RuleResult("weight", False, f"Weight {d.weight_kg:.0f} kg is below the minimum of {mn} kg")
    conf = 0.9 if d.weight_kg < mn + 5 else 1.0
    return RuleResult("weight", True, f"Weight {d.weight_kg:.0f} kg meets the {mn} kg minimum", conf)


def rule_donation_gap(d: DonorLike, ctx: Context) -> RuleResult:
    gaps = ctx.rules["MIN_GAP_DAYS"]
    sex_gaps = gaps.get(d.sex, gaps["F"])  # unknown sex -> use the stricter table
    min_gap = sex_gaps.get(ctx.component, sex_gaps["WHOLE_BLOOD"])
    if d.last_donation_date is None:
        # Self-declared "never donated" cannot be verified -> slight doubt.
        return RuleResult("donation_gap", True, "No previous donation recorded", 0.95)
    days = (ctx.today - d.last_donation_date).days
    if days < min_gap:
        next_ok = d.last_donation_date + timedelta(days=min_gap)
        return RuleResult("donation_gap", False, f"Last donated {days} days ago; eligible again from {next_ok:%d %b %Y} ({min_gap}-day gap)")
    return RuleResult("donation_gap", True, f"Last donated {days} days ago (minimum gap {min_gap} days)")


def rule_deferrals(d: DonorLike, ctx: Context) -> RuleResult:
    active = [(reason, until) for reason, until in ctx.active_deferrals if until >= ctx.today]
    if active:
        reason, until = max(active, key=lambda x: x[1])
        return RuleResult("deferral", False, f"Self-declared deferral: {reason} (until {until:%d %b %Y})")
    return RuleResult("deferral", True, "No active deferrals")


def rule_fatigue(d: DonorLike, ctx: Context) -> RuleResult:
    hours = ctx.rules["PAGING_COOLDOWN_HOURS"]
    if d.last_paged_at and ctx.now - d.last_paged_at < timedelta(hours=hours):
        ago = (ctx.now - d.last_paged_at).total_seconds() / 3600
        return RuleResult("fatigue", False, f"Paged {ago:.1f} h ago; resting for {hours} h to avoid alert fatigue")
    return RuleResult("fatigue", True, "Not paged recently")


RULES: list[Callable[[DonorLike, Context], RuleResult]] = [
    rule_active, rule_consent, rule_age, rule_weight, rule_donation_gap, rule_deferrals, rule_fatigue,
]


def evaluate(
    donor: DonorLike,
    component: str,
    now: datetime,
    active_deferrals: Iterable[tuple[str, date]] | None = None,
    rules: dict[str, Any] | None = None,
    skip: Iterable[str] = (),
) -> EligibilityResult:
    """Run every pre-screening rule for ``donor``.

    ``active_deferrals`` may be passed in (reason, until_date) form to avoid a
    DB query per donor; if omitted and the donor is a model instance, they are
    loaded from the database. ``skip`` lets a caller ignore named rules (e.g.
    the donor self-check page skips "fatigue").
    """
    if active_deferrals is None:
        active_deferrals = []
        if hasattr(donor, "deferrals"):
            active_deferrals = list(donor.deferrals.values_list("reason", "until_date"))
    ctx = Context(component=component, now=now, rules=rules or settings.ELIGIBILITY_RULES, active_deferrals=tuple(active_deferrals))
    skip = set(skip)
    return EligibilityResult([rule(donor, ctx) for rule in RULES if rule.__name__.removeprefix("rule_") not in skip])
