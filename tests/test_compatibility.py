"""Exhaustive compatibility tests: every donor × recipient × component combination."""
from __future__ import annotations

import itertools

import pytest

from apps.matching.compatibility import (
    ALL_TYPES,
    BOMBAY,
    COMPONENTS,
    PLASMA,
    PLATELETS,
    RED_CELLS,
    STANDARD_TYPES,
    WHOLE_BLOOD,
    compatible_donor_types,
    is_compatible,
    preference,
)

# Reference table for red cells, written out by hand (recipient -> allowed donors).
RED_CELL_TABLE = {
    "O-": {"O-"},
    "O+": {"O-", "O+"},
    "A-": {"O-", "A-"},
    "A+": {"O-", "O+", "A-", "A+"},
    "B-": {"O-", "B-"},
    "B+": {"O-", "O+", "B-", "B+"},
    "AB-": {"O-", "A-", "B-", "AB-"},
    "AB+": set(STANDARD_TYPES),
}

# Plasma: reversed ABO, Rh irrelevant.
PLASMA_TABLE = {
    "O": {"O", "A", "B", "AB"},
    "A": {"A", "AB"},
    "B": {"B", "AB"},
    "AB": {"AB"},
}


def _abo(t: str) -> str:
    return t[:-1]


@pytest.mark.parametrize("donor,recipient", list(itertools.product(STANDARD_TYPES, STANDARD_TYPES)))
def test_red_cells_every_pair(donor: str, recipient: str) -> None:
    assert is_compatible(donor, recipient, RED_CELLS) == (donor in RED_CELL_TABLE[recipient])


@pytest.mark.parametrize("donor,recipient", list(itertools.product(STANDARD_TYPES, STANDARD_TYPES)))
def test_plasma_every_pair(donor: str, recipient: str) -> None:
    assert is_compatible(donor, recipient, PLASMA) == (_abo(donor) in PLASMA_TABLE[_abo(recipient)])


@pytest.mark.parametrize("donor,recipient", list(itertools.product(STANDARD_TYPES, STANDARD_TYPES)))
def test_platelets_every_pair(donor: str, recipient: str) -> None:
    abo_ok = _abo(donor) in PLASMA_TABLE[_abo(recipient)]
    rh_ok = recipient.endswith("+") or donor.endswith("-")
    assert is_compatible(donor, recipient, PLATELETS) == (abo_ok and rh_ok)


@pytest.mark.parametrize("donor,recipient", list(itertools.product(STANDARD_TYPES, STANDARD_TYPES)))
def test_whole_blood_every_pair(donor: str, recipient: str) -> None:
    expected = _abo(donor) == _abo(recipient) and (recipient.endswith("+") or donor.endswith("-"))
    assert is_compatible(donor, recipient, WHOLE_BLOOD) == expected


def test_o_negative_is_universal_red_cell_donor() -> None:
    assert all(is_compatible("O-", r, RED_CELLS) for r in STANDARD_TYPES)


def test_ab_is_universal_plasma_donor() -> None:
    assert all(is_compatible("AB+", r, PLASMA) and is_compatible("AB-", r, PLASMA) for r in STANDARD_TYPES)


def test_ab_positive_is_universal_red_cell_recipient() -> None:
    assert set(compatible_donor_types("AB+", RED_CELLS)) == set(STANDARD_TYPES)


def test_o_negative_red_cell_recipient_only_from_o_negative() -> None:
    assert compatible_donor_types("O-", RED_CELLS) == ["O-"]


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("other", STANDARD_TYPES)
def test_bombay_donor_reserved_for_bombay(component: str, other: str) -> None:
    assert not is_compatible(BOMBAY, other, component)
    assert is_compatible(BOMBAY, BOMBAY, component)


@pytest.mark.parametrize("donor", STANDARD_TYPES)
def test_bombay_recipient(donor: str) -> None:
    # Red-cell-containing products must come from Bombay donors only.
    assert not is_compatible(donor, BOMBAY, RED_CELLS)
    assert not is_compatible(donor, BOMBAY, WHOLE_BLOOD)
    # Plasma / platelets: Bombay recipients lack A, B and H antigens.
    assert is_compatible(donor, BOMBAY, PLASMA)
    assert is_compatible(donor, BOMBAY, PLATELETS)


@pytest.mark.parametrize("component", COMPONENTS)
@pytest.mark.parametrize("t", ALL_TYPES)
def test_identical_is_always_compatible_and_preferred(component: str, t: str) -> None:
    assert is_compatible(t, t, component)
    assert preference(t, t, component) == 1.0


def test_preference_is_zero_when_incompatible() -> None:
    assert preference("A+", "O-", RED_CELLS) == 0.0
    assert 0 < preference("O-", "A+", RED_CELLS) < 1


def test_unknown_inputs_raise() -> None:
    with pytest.raises(ValueError):
        is_compatible("C+", "O+", RED_CELLS)
    with pytest.raises(ValueError):
        is_compatible("O+", "O+", "SERUM")
