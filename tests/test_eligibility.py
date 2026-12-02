"""Eligibility rules engine tests (no database needed)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from apps.matching.eligibility import evaluate

NOW = datetime(2026, 6, 15, 10, 0, tzinfo=timezone.utc)
TODAY = NOW.date()
RULES = {
    "MIN_AGE": 18,
    "MAX_AGE": 65,
    "MIN_WEIGHT_KG": 45,
    "MIN_GAP_DAYS": {
        "M": {"WHOLE_BLOOD": 90, "RED_CELLS": 90, "PLATELETS": 14, "PLASMA": 14},
        "F": {"WHOLE_BLOOD": 120, "RED_CELLS": 120, "PLATELETS": 14, "PLASMA": 14},
    },
    "PAGING_COOLDOWN_HOURS": 12,
    "REQUIRE_CONSENT": True,
}


def donor(**kw) -> SimpleNamespace:
    base = dict(
        dob=date(1995, 1, 1), weight_kg=70.0, sex="M", last_donation_date=date(2025, 1, 1),
        last_paged_at=None, consent_given=True, is_active=True,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def run(d, component="RED_CELLS", deferrals=()):
    return evaluate(d, component, NOW, active_deferrals=list(deferrals), rules=RULES)


def failed(res) -> set[str]:
    return {r.rule for r in res.failures}


def test_healthy_donor_passes_with_full_confidence() -> None:
    res = run(donor())
    assert res.eligible
    assert res.confidence == 1.0
    assert "medical staff" in res.summary


@pytest.mark.parametrize("age,ok", [(17, False), (18, True), (40, True), (65, True), (66, False)])
def test_age_bounds(age: int, ok: bool) -> None:
    dob = date(TODAY.year - age, TODAY.month, TODAY.day)
    res = run(donor(dob=dob))
    assert ("age" not in failed(res)) is ok


def test_age_turns_18_tomorrow_fails() -> None:
    dob = date(TODAY.year - 18, TODAY.month, TODAY.day) + timedelta(days=1)
    assert "age" in failed(run(donor(dob=dob)))


@pytest.mark.parametrize("w,ok", [(44.9, False), (45, True), (80, True)])
def test_weight(w: float, ok: bool) -> None:
    assert ("weight" not in failed(run(donor(weight_kg=w)))) is ok


def test_low_weight_reduces_confidence() -> None:
    assert run(donor(weight_kg=47)).confidence < 1.0


@pytest.mark.parametrize("sex,days,ok", [("M", 89, False), ("M", 90, True), ("F", 119, False), ("F", 120, True)])
def test_whole_blood_gap_by_sex(sex: str, days: int, ok: bool) -> None:
    res = run(donor(sex=sex, last_donation_date=TODAY - timedelta(days=days)), component="WHOLE_BLOOD")
    assert ("donation_gap" not in failed(res)) is ok


def test_platelet_gap_is_shorter() -> None:
    res = run(donor(last_donation_date=TODAY - timedelta(days=20)), component="PLATELETS")
    assert res.eligible


def test_gap_failure_reason_mentions_next_date() -> None:
    res = run(donor(last_donation_date=TODAY - timedelta(days=30)))
    assert "eligible again from" in res.summary


def test_never_donated_passes_with_slight_doubt() -> None:
    res = run(donor(last_donation_date=None))
    assert res.eligible and res.confidence == pytest.approx(0.95)


def test_active_deferral_blocks() -> None:
    res = run(donor(), deferrals=[("Recent tattoo", TODAY + timedelta(days=10))])
    assert not res.eligible
    assert "Recent tattoo" in res.summary


def test_expired_deferral_ignored() -> None:
    assert run(donor(), deferrals=[("Antibiotics", TODAY - timedelta(days=1))]).eligible


def test_consent_required() -> None:
    assert "consent" in failed(run(donor(consent_given=False)))


def test_inactive_donor_blocked() -> None:
    assert "active" in failed(run(donor(is_active=False)))


@pytest.mark.parametrize("hours,ok", [(2, False), (11.9, False), (12.1, True)])
def test_fatigue_protection(hours: float, ok: bool) -> None:
    res = run(donor(last_paged_at=NOW - timedelta(hours=hours)))
    assert ("fatigue" not in failed(res)) is ok


def test_skip_rule() -> None:
    d = donor(last_paged_at=NOW - timedelta(hours=1))
    assert evaluate(d, "RED_CELLS", NOW, active_deferrals=[], rules=RULES, skip=["fatigue"]).eligible


def test_failed_donor_has_zero_confidence() -> None:
    assert run(donor(weight_kg=40)).confidence == 0.0


def test_multiple_failures_all_reported() -> None:
    res = run(donor(weight_kg=40, consent_given=False))
    assert failed(res) == {"weight", "consent"}
