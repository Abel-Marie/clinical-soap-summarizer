"""Shared phrase builders for note statements (used by the reference renderer and the offline
template generator, so both write medications and findings in an extractable form)."""

from __future__ import annotations

from collections.abc import Sequence

from clinical_soap_summarizer.data.numbers import format_number

FREQ_TEXT: dict[str, str] = {
    "QD": "daily",
    "QHS": "at bedtime",
    "BID": "BID",
    "TID": "TID",
    "QID": "QID",
    "QWEEK": "weekly",
}
ROUTE_TEXT: dict[str, str] = {
    "PO": "PO",
    "INH": "inhaled",
    "SC": "SC",
    "IV": "IV",
    "TOP": "topical",
}

SITE_WORDS = {
    "knee",
    "shoulder",
    "ankle",
    "ear",
    "leg",
    "back",
    "hip",
    "wrist",
    "elbow",
    "foot",
    "arm",
}


def med_phrase(
    generic: str,
    strength: float | None,
    unit: str | None,
    route: str | None,
    frequency: str | None,
    prn: bool = False,
) -> str:
    parts = [generic]
    if strength is not None and unit:
        parts.append(f"{format_number(strength)} {unit}")
    if route:
        parts.append(ROUTE_TEXT.get(route, route))
    if frequency:
        parts.append(FREQ_TEXT.get(frequency, frequency))
    if prn:
        parts.append("PRN")
    return " ".join(parts)


def change_phrase(
    verb: str,
    generic: str,
    previous: float | None,
    new: float | None,
    unit: str | None,
    route: str | None,
    frequency: str | None,
) -> str:
    """'Increase lisinopril from 10 to 20 mg PO daily'."""
    tail = " ".join(
        p
        for p in (ROUTE_TEXT.get(route or "", route or ""), FREQ_TEXT.get(frequency or "", ""))
        if p
    )
    if new is None or not unit:
        return f"{verb} {generic}"
    if previous is not None:
        core = f"{verb} {generic} from {format_number(previous)} to {format_number(new)} {unit}"
    else:
        core = f"{verb} {generic} to {format_number(new)} {unit}"
    return f"{core} {tail}".strip()


def finding_phrase(concept: str, laterality: str | None) -> str:
    """'knee pain' + 'left' -> 'left knee pain'."""
    first = concept.split(" ", 1)[0]
    if laterality and first in SITE_WORDS:
        return f"{laterality} {concept}"
    if laterality:
        return f"{concept} ({laterality})"
    return concept


def join_list(items: Sequence[str], conj: str = "and") -> str:
    items = list(items)
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} {conj} {items[1]}"
    return f"{', '.join(items[:-1])}, {conj} {items[-1]}"


def follow_up_phrase(amount: int, period: str) -> str:
    unit = period if amount != 1 else period.rstrip("s")
    return f"follow up in {amount} {unit}"


def cap(text: str) -> str:
    return text[:1].upper() + text[1:]
