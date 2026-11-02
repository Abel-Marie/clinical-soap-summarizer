"""Structured SOAP note schema. Every statement carries the transcript turn IDs it came from."""

from __future__ import annotations

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, Field

Section = Literal["subjective", "objective", "assessment", "plan"]
SECTIONS: tuple[Section, ...] = ("subjective", "objective", "assessment", "plan")
PREFIX: dict[Section, str] = {"subjective": "S", "objective": "O", "assessment": "A", "plan": "P"}


class Statement(BaseModel):
    statement_id: str
    text: str
    evidence_turn_ids: list[int] = Field(default_factory=list)


class NoteHeader(BaseModel):
    """The only place identifiers are allowed (PHI-SCAN ignores these fields)."""

    patient_name: str | None = None
    dob: str | None = None
    mrn: str | None = None
    encounter_date: str | None = None


class SOAPNote(BaseModel):
    encounter_id: str
    header: NoteHeader = Field(default_factory=NoteHeader)
    subjective: list[Statement] = Field(default_factory=list)
    objective: list[Statement] = Field(default_factory=list)
    assessment: list[Statement] = Field(default_factory=list)
    plan: list[Statement] = Field(default_factory=list)
    generator: str = "unknown"

    def section(self, name: Section) -> list[Statement]:
        return list(getattr(self, name))

    def statements(self) -> list[tuple[Section, Statement]]:
        return [(name, st) for name in SECTIONS for st in self.section(name)]

    def statement(self, statement_id: str) -> Statement:
        for _, st in self.statements():
            if st.statement_id == statement_id:
                return st
        raise KeyError(statement_id)

    def section_of(self, statement_id: str) -> Section:
        for name, st in self.statements():
            if st.statement_id == statement_id:
                return name
        raise KeyError(statement_id)

    def body_text(self) -> str:
        return "\n".join(st.text for _, st in self.statements())

    def render(self, *, evidence: bool = True) -> str:
        lines = []
        h = self.header
        lines.append(
            f"Patient: {h.patient_name or '-'} | DOB: {h.dob or '-'} | MRN: {h.mrn or '-'} | "
            f"Date: {h.encounter_date or '-'}"
        )
        for name in SECTIONS:
            lines.append("")
            lines.append(name.upper())
            for st in self.section(name):
                cite = f"  [turns {', '.join(map(str, st.evidence_turn_ids))}]" if evidence else ""
                lines.append(f"- {st.text}{cite}")
        return "\n".join(lines)

    def content_hash(self) -> str:
        payload = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @classmethod
    def from_sections(
        cls,
        encounter_id: str,
        sections: dict[Section, list[tuple[str, list[int]]]],
        *,
        header: NoteHeader | None = None,
        generator: str = "unknown",
    ) -> SOAPNote:
        """Build a note from (text, evidence) pairs, numbering statements S1.., O1.., ..."""
        built: dict[str, list[Statement]] = {}
        for name in SECTIONS:
            built[name] = [
                Statement(
                    statement_id=f"{PREFIX[name]}{i}",
                    text=text,
                    evidence_turn_ids=sorted(set(ev)),
                )
                for i, (text, ev) in enumerate(sections.get(name, []), start=1)
            ]
        return cls(
            encounter_id=encounter_id,
            header=header or NoteHeader(),
            generator=generator,
            **built,
        )
