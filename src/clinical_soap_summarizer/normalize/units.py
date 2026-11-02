"""Unit and frequency normalisation.

A small explicit table instead of ``pint``: the checklist needs exactly these conversions and
needs them to be exact and inspectable (mg / mcg / g mass units, dosing frequency → doses per
day, °F/°C and lb/kg for vitals). Non-mass units (``units``, ``mL``, ``puffs``) are compared
only with the same unit — converting mL to mg needs a concentration this project never has.
"""

from __future__ import annotations

import math

MASS_TO_MG: dict[str, float] = {"mg": 1.0, "mcg": 0.001, "g": 1000.0}

DOSES_PER_DAY: dict[str, float] = {
    "QD": 1.0,
    "QHS": 1.0,
    "BID": 2.0,
    "TID": 3.0,
    "QID": 4.0,
    "QWEEK": 1.0 / 7.0,
}

FREQUENCY_LABEL: dict[str, str] = {
    "QD": "daily",
    "QHS": "at bedtime",
    "BID": "BID",
    "TID": "TID",
    "QID": "QID",
    "QWEEK": "weekly",
}


def is_mass(unit: str | None) -> bool:
    return unit in MASS_TO_MG


def to_mg(value: float, unit: str) -> float | None:
    factor = MASS_TO_MG.get(unit)
    return None if factor is None else value * factor


def convert(value: float, unit: str, target: str) -> float | None:
    """Convert between mass units; identity for identical non-mass units; else None."""
    if unit == target:
        return value
    mg = to_mg(value, unit)
    if mg is None or target not in MASS_TO_MG:
        return None
    return mg / MASS_TO_MG[target]


def same_amount(a: float, unit_a: str, b: float, unit_b: str, rel_tol: float = 1e-6) -> bool:
    b_in_a = convert(b, unit_b, unit_a)
    return b_in_a is not None and math.isclose(a, b_in_a, rel_tol=rel_tol)


def amount_ratio(a: float, unit_a: str, b: float, unit_b: str) -> float | None:
    """a / b after converting b into a's unit (None if not comparable or b == 0)."""
    b_in_a = convert(b, unit_b, unit_a)
    if b_in_a is None or b_in_a == 0:
        return None
    return a / b_in_a


def is_factor(ratio: float | None, factor: float, tol: float = 1e-6) -> bool:
    """True when ratio is factor or 1/factor (e.g. a 10x error in either direction)."""
    if ratio is None or ratio <= 0:
        return False
    return math.isclose(ratio, factor, rel_tol=tol) or math.isclose(ratio, 1 / factor, rel_tol=tol)


def daily_amount(
    strength: float, unit: str, frequency: str | None, prn: bool = False
) -> tuple[float, str] | None:
    """Total scheduled amount per day. PRN without a schedule returns the single dose (the
    smallest amount that could be taken in a day)."""
    if frequency in DOSES_PER_DAY:
        return strength * DOSES_PER_DAY[frequency], unit
    if prn:
        return strength, unit
    return None


def f_to_c(f: float) -> float:
    return (f - 32.0) * 5.0 / 9.0


def c_to_f(c: float) -> float:
    return c * 9.0 / 5.0 + 32.0


def temp_in_f(value: float, unit: str) -> float:
    return c_to_f(value) if unit.upper().startswith("C") else value


def weight_in_lb(value: float, unit: str) -> float:
    return value * 2.20462 if unit.lower().startswith("k") else value
