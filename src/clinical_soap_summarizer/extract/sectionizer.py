"""Sentence splitting and clinical-note sectionizing.

``split_sentences`` is used on transcript turns and note statements. ``sectionize`` maps the
free-text headers used by ACI-Bench-style reference notes (CHIEF COMPLAINT, PHYSICAL EXAM,
ASSESSMENT AND PLAN, ...) onto the four SOAP sections.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

SoapSection = Literal["subjective", "objective", "assessment", "plan"]

# Split after . ! ? when followed by whitespace (so "7.5 mg" stays intact). Semicolons do not end
# a sentence: notes use them inside lists ("penicillin (hives); possible sulfa (rash)").
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")

HEADER_MAP: tuple[tuple[str, SoapSection], ...] = (
    (r"assessment\s*(?:and|&|/)\s*plan|a\s*/\s*p", "plan"),
    (
        r"chief complaint|cc|history of present illness|hpi|subjective|review of systems|ros",
        "subjective",
    ),
    (
        r"(?:current )?medications|meds|allerg(?:y|ies)|social history|family history|past medical history|pmh",
        "subjective",
    ),
    (r"genhx|fam/sochx|pastmedicalhx", "subjective"),
    (r"physical exam(?:ination)?|exam|vitals|vital signs|objective|results|labs", "objective"),
    (r"assessment|impression|diagnos[ie]s", "assessment"),
    (r"plan|disposition|follow[- ]?up", "plan"),
)

_HEADER_LINE = re.compile(r"^\s*([A-Za-z][A-Za-z /&-]{1,40}?)\s*:?\s*$")


@dataclass(frozen=True)
class Sentence:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Section:
    header: str
    soap: SoapSection
    text: str


def split_sentences(text: str) -> list[Sentence]:
    out: list[Sentence] = []
    pos = 0
    for m in _SENTENCE_END.finditer(text):
        chunk = text[pos : m.start()]
        if chunk.strip():
            lead = len(chunk) - len(chunk.lstrip())
            out.append(Sentence(chunk.strip(), pos + lead, m.start()))
        pos = m.end()
    tail = text[pos:]
    if tail.strip():
        lead = len(tail) - len(tail.lstrip())
        out.append(Sentence(tail.strip(), pos + lead, len(text)))
    return out


def classify_header(header: str) -> SoapSection | None:
    h = header.strip().lower().rstrip(":")
    for pattern, soap in HEADER_MAP:
        if re.fullmatch(pattern, h):
            return soap
    return None


def sectionize(note_text: str) -> list[Section]:
    """Split a free-text note into sections by header lines. Text before the first recognised
    header is treated as subjective."""
    sections: list[Section] = []
    header, soap = "PREAMBLE", "subjective"
    buf: list[str] = []
    for line in note_text.replace("\r\n", "\n").split("\n"):
        m = _HEADER_LINE.match(line)
        mapped = classify_header(m.group(1)) if m else None
        if m and mapped and (line.strip().isupper() or line.strip().endswith(":")):
            if any(b.strip() for b in buf):
                sections.append(Section(header, soap, "\n".join(buf).strip()))  # type: ignore[arg-type]
            header, soap, buf = m.group(1).strip(), mapped, []
        else:
            buf.append(line)
    if any(b.strip() for b in buf):
        sections.append(Section(header, soap, "\n".join(buf).strip()))  # type: ignore[arg-type]
    return sections
