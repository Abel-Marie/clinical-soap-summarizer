"""Regex PHI scanner for note bodies.

Presidio-style pattern recognisers (SSN, phone, email, MRN, date of birth) implemented directly
with ``re`` — no NER model, so names are *not* detected unless they match the patient name in the
note header. Header fields are the only place identifiers are allowed; this scanner is applied to
statement text only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from clinical_soap_summarizer.generate.schema import NoteHeader

MONTHS = [
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
]


@dataclass(frozen=True)
class Recognizer:
    kind: str
    pattern: re.Pattern[str]


RECOGNIZERS: tuple[Recognizer, ...] = (
    Recognizer("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    Recognizer(
        "PHONE",
        re.compile(r"(?:\(\d{3}\)\s*|\b\d{3}[-.\s])\d{3}[-.]\d{4}\b|\b\d{3}-\d{4}\b"),
    ),
    Recognizer("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    Recognizer("MRN", re.compile(r"\b(?:MRN|medical record(?: number)?)\b[\s:#]*\d{5,}", re.I)),
    Recognizer(
        "DOB",
        re.compile(
            r"\b(?:DOB|D\.O\.B\.|date of birth|born(?: on)?)\b[\s:]*"
            r"(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|[A-Z][a-z]+ \d{1,2},? \d{4})",
            re.I,
        ),
    ),
)


@dataclass(frozen=True)
class PhiHit:
    kind: str
    text: str
    start: int
    end: int


def _dob_variants(dob: str) -> list[str]:
    try:
        d = date.fromisoformat(dob)
    except ValueError:
        return [dob]
    return [
        d.isoformat(),
        f"{d.month}/{d.day}/{d.year}",
        f"{d.month:02d}/{d.day:02d}/{d.year}",
        f"{MONTHS[d.month - 1].capitalize()} {d.day}, {d.year}",
        f"{MONTHS[d.month - 1].capitalize()} {d.day} {d.year}",
    ]


def scan(text: str, header: NoteHeader | None = None) -> list[PhiHit]:
    hits: list[PhiHit] = []
    for rec in RECOGNIZERS:
        for m in rec.pattern.finditer(text):
            hits.append(PhiHit(rec.kind, m.group(0), m.start(), m.end()))
    if header is not None:
        literals: list[tuple[str, str]] = []
        if header.mrn:
            literals.append(("MRN", header.mrn))
        if header.dob:
            literals += [("DOB", v) for v in _dob_variants(header.dob)]
        if header.patient_name:
            literals.append(("NAME", header.patient_name))
        for kind, value in literals:
            for m in re.finditer(re.escape(value), text, re.IGNORECASE):
                if not any(h.start <= m.start() < h.end for h in hits):
                    hits.append(PhiHit(kind, m.group(0), m.start(), m.end()))
    return sorted(hits, key=lambda h: h.start)
