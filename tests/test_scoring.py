"""Scoring and candidate search tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as tz

import pytest
from django.utils import timezone

from apps.matching.scoring import Candidate, match_score, search_candidates, select_wave, time_factor

NOW = datetime(2026, 6, 15, 12, 0, tzinfo=tz.utc)


def test_match_score_is_product() -> None:
    assert match_score(0.8, 0.9, 0.5) == pytest.approx(0.36)


def test_time_factor_prefers_closer_donors_for_critical() -> None:
    deadline = NOW + timedelta(hours=3)
    assert time_factor(NOW, 10, deadline, "CRITICAL") > time_factor(NOW, 40, deadline, "CRITICAL")


def test_urgency_changes_proximity_weight() -> None:
    deadline = NOW + timedelta(hours=3)
    assert time_factor(NOW, 40, deadline, "NORMAL") > time_factor(NOW, 40, deadline, "CRITICAL")


def test_time_factor_penalises_late_arrival_heavily() -> None:
    deadline = NOW + timedelta(minutes=30)
    on_time = time_factor(NOW, 20, deadline, "NORMAL")
    late = time_factor(NOW, 84, deadline, "NORMAL")  # ~60 min late
    assert late < on_time * 0.2
    assert late >= 0.05  # floor


def _cand(p: float) -> Candidate:
    return Candidate(donor=None, distance_km=1, eta_minutes=5, features={}, eligibility_confidence=1, show_up_probability=p, time_factor=1)


def test_select_wave_smallest_prefix_reaching_target() -> None:
    cands = [_cand(0.9), _cand(0.8), _cand(0.7), _cand(0.5), _cand(0.4)]
    wave = select_wave(cands, target_units=2.0, max_size=10)
    assert len(wave) == 3  # 0.9 + 0.8 = 1.7 < 2.0; + 0.7 = 2.4


def test_select_wave_respects_max_size() -> None:
    assert len(select_wave([_cand(0.1)] * 50, target_units=3.0, max_size=8)) == 8


def test_select_wave_empty() -> None:
    assert select_wave([], 2.0, 10) == []


@pytest.mark.django_db
def test_search_filters_incompatible_far_and_ineligible(make_donor, make_request) -> None:
    good = make_donor(km_north=1)
    make_donor(group="A", rh="POS", km_north=1)          # incompatible with O-
    make_donor(km_north=40)                             # outside radius
    make_donor(km_north=2, weight_kg=40)                # ineligible
    req = make_request(group="O-")
    res = search_candidates(req, timezone.now())
    ids = [c.donor.id for c in res.candidates]
    assert ids == [good.id]
    assert res.ineligible_reasons["weight"] == 1


@pytest.mark.django_db
def test_ranking_orders_by_score(make_donor, make_request) -> None:
    reliable_near = make_donor(km_north=1, response_rate=0.95)
    flaky_far = make_donor(km_north=9, response_rate=0.1)
    req = make_request()
    res = search_candidates(req, timezone.now())
    assert [c.donor.id for c in res.candidates] == [reliable_near.id, flaky_far.id]
    assert all(0 <= c.score <= 1 for c in res.candidates)


@pytest.mark.django_db
def test_identical_type_preferred_over_universal(make_donor, make_request) -> None:
    o_neg = make_donor(group="O", rh="NEG", km_north=1)
    a_pos = make_donor(group="A", rh="POS", km_north=1)
    req = make_request(group="A+")
    res = {c.donor.id: c for c in search_candidates(req, timezone.now()).candidates}
    assert res[a_pos.id].eligibility_confidence > res[o_neg.id].eligibility_confidence
