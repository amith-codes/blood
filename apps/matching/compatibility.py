"""Component-aware ABO / Rh compatibility.

Blood types are written as short codes: "O-", "O+", "A-", "A+", "B-", "B+",
"AB-", "AB+" and "BOMBAY" (hh / Oh phenotype).

Rules implemented
-----------------
RED_CELLS
    Donor red cells carry ABO antigens; the recipient's plasma has antibodies
    against any antigen they lack. So the donor's antigens must be a subset of
    the recipient's antigens. Rh-negative recipients must receive Rh-negative
    cells; Rh-positive recipients may receive either. O- is the universal
    red-cell donor, AB+ the universal recipient.

PLASMA
    Plasma carries *antibodies*, not red-cell antigens, so the rule is
    reversed: the recipient's antigens must be a subset of the donor's
    antigens (the donor must not have antibodies against them). AB is the
    universal plasma donor, O the universal plasma recipient. Rh does not
    matter for plasma (no red cells).

PLATELETS
    Platelets are suspended in donor plasma, so we apply the plasma (reversed)
    ABO rule to avoid passive anti-A / anti-B haemolysis; ABO-identical units
    are preferred (see ``preference``). Platelet units contain trace red cells,
    so Rh-negative recipients are only matched with Rh-negative donors to avoid
    anti-D sensitisation (particularly important for women of child-bearing age).
    The blood bank may still issue ABO-incompatible platelets in practice;
    this module only decides who we *page*.

WHOLE_BLOOD
    Whole blood contains both red cells and plasma, so the only safe match is
    ABO-identical, with the red-cell Rh rule.

BOMBAY phenotype (hh)
    Bombay individuals lack the H antigen and carry anti-H, anti-A and anti-B.
    * As recipients of red cells / whole blood they can only receive Bombay blood.
    * As recipients of plasma / platelets they lack all ABO/H antigens, so any
      plasma is acceptable (they behave like group O recipients).
    * As donors, their red cells would technically suit anyone, but the
      population is tiny (~1 in 10,000 in India) so we *reserve* them for
      Bombay recipients and never page them for routine requests. Their plasma
      contains anti-H and is only given to Bombay recipients.
"""
from __future__ import annotations

from typing import Iterable

RED_CELLS = "RED_CELLS"
PLATELETS = "PLATELETS"
PLASMA = "PLASMA"
WHOLE_BLOOD = "WHOLE_BLOOD"
COMPONENTS = (RED_CELLS, PLATELETS, PLASMA, WHOLE_BLOOD)

BOMBAY = "BOMBAY"
STANDARD_TYPES = ("O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+")
ALL_TYPES = STANDARD_TYPES + (BOMBAY,)

_ANTIGENS = {"O": frozenset(), "A": frozenset({"A"}), "B": frozenset({"B"}), "AB": frozenset({"A", "B"})}


def parse_type(code: str) -> tuple[str, bool]:
    """Split "AB-" into ("AB", False). Raises ValueError on unknown codes."""
    code = code.strip().upper()
    if code not in STANDARD_TYPES:
        raise ValueError(f"Unknown blood type: {code!r}")
    return code[:-1], code[-1] == "+"


def type_code(abo: str, rh_positive: bool, bombay: bool = False) -> str:
    """Build a type code from parts."""
    return BOMBAY if bombay else f"{abo}{'+' if rh_positive else '-'}"


def _rh_ok_for_cells(donor_pos: bool, recipient_pos: bool) -> bool:
    # Rh- recipients must not be exposed to RhD antigen.
    return recipient_pos or not donor_pos


def is_compatible(donor: str, recipient: str, component: str) -> bool:
    """Can ``donor`` give ``component`` to ``recipient``?"""
    if component not in COMPONENTS:
        raise ValueError(f"Unknown component: {component!r}")

    if donor == BOMBAY or recipient == BOMBAY:
        if donor == BOMBAY:
            # Reserved for Bombay recipients only (see module docstring).
            return recipient == BOMBAY
        # Recipient is Bombay, donor is standard.
        return component in (PLASMA, PLATELETS)

    d_abo, d_pos = parse_type(donor)
    r_abo, r_pos = parse_type(recipient)
    d_ag, r_ag = _ANTIGENS[d_abo], _ANTIGENS[r_abo]

    if component == RED_CELLS:
        return d_ag <= r_ag and _rh_ok_for_cells(d_pos, r_pos)
    if component == PLASMA:
        return r_ag <= d_ag
    if component == PLATELETS:
        return r_ag <= d_ag and _rh_ok_for_cells(d_pos, r_pos)
    # WHOLE_BLOOD
    return d_abo == r_abo and _rh_ok_for_cells(d_pos, r_pos)


def compatible_donor_types(recipient: str, component: str) -> list[str]:
    """All donor type codes that may be paged for this recipient/component."""
    return [t for t in ALL_TYPES if is_compatible(t, recipient, component)]


def preference(donor: str, recipient: str, component: str) -> float:
    """Clinical preference in [0, 1]. 1.0 = identical type, lower = compatible but not identical.

    Used as part of eligibility confidence so identical units rank first,
    which also conserves universal donors (O-) for when they are truly needed.
    """
    if not is_compatible(donor, recipient, component):
        return 0.0
    if donor == recipient:
        return 1.0
    if component == PLATELETS:
        return 0.85
    return 0.92


def split_types(codes: Iterable[str]) -> list[tuple[str, str, bool]]:
    """Convert type codes into (abo, rh_db_value, is_bombay) tuples for ORM filters."""
    out = []
    for c in codes:
        if c == BOMBAY:
            out.append(("O", "", True))
        else:
            abo, pos = parse_type(c)
            out.append((abo, "POS" if pos else "NEG", False))
    return out
