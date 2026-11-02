"""Typed transcript and synthetic-encounter schema.

A :class:`Transcript` is the only thing the note generator and the checklist see. An
:class:`Encounter` additionally carries the simulator's ground truth (facts with stable IDs),
which is used *only* for evaluation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Speaker = Literal["doctor", "patient"]
MedAction = Literal["continue", "start", "stop", "increase", "decrease"]
VitalKind = Literal["bp", "hr", "temp", "spo2", "weight"]
Laterality = Literal["left", "right", "bilateral"]


class Turn(BaseModel):
    turn_id: int
    speaker: Speaker
    text: str
    # Ground-truth fact IDs mentioned in this turn (simulator only; empty for external datasets).
    fact_ids: list[str] = Field(default_factory=list)


class Transcript(BaseModel):
    encounter_id: str
    source: str = "synthetic"
    turns: list[Turn]

    @property
    def turn_ids(self) -> set[int]:
        return {t.turn_id for t in self.turns}

    def turn(self, turn_id: int) -> Turn:
        for t in self.turns:
            if t.turn_id == turn_id:
                return t
        raise KeyError(turn_id)

    def render(self) -> str:
        return "\n".join(f"[{t.turn_id}] {t.speaker.upper()}: {t.text}" for t in self.turns)


class PatientHeader(BaseModel):
    """Identifiers that may appear in the note header and nowhere else."""

    name: str
    dob: str
    mrn: str
    sex: Literal["F", "M"]
    age: int
    phone: str
    encounter_date: str


class MedicationFact(BaseModel):
    fact_id: str
    generic: str
    rxcui: str
    spoken_name: str
    strength: float | None
    unit: str | None
    frequency: str | None
    route: str = "PO"
    action: MedAction
    previous_strength: float | None = None
    prn: bool = False


class AllergyFact(BaseModel):
    fact_id: str
    substance: str
    reaction: str | None = None
    uncertain: bool = False


class FindingFact(BaseModel):
    fact_id: str
    concept: str
    present: bool
    laterality: Laterality | None = None
    source: Literal["history", "exam"] = "history"


class VitalFact(BaseModel):
    fact_id: str
    kind: VitalKind
    value: float
    value2: float | None = None
    unit: str


class ConditionFact(BaseModel):
    fact_id: str
    name: str
    chronic: bool
    laterality: Laterality | None = None


class FamilyHistoryFact(BaseModel):
    fact_id: str
    relative: str
    concept: str


class FollowUpFact(BaseModel):
    fact_id: str
    amount: int
    period: Literal["days", "weeks", "months"]


class Encounter(BaseModel):
    encounter_id: str
    header: PatientHeader
    visit_type: str
    conditions: list[ConditionFact]
    medications: list[MedicationFact]
    allergies: list[AllergyFact]
    nkda: bool
    findings: list[FindingFact]
    vitals: list[VitalFact]
    family_history: list[FamilyHistoryFact] = Field(default_factory=list)
    follow_up: FollowUpFact
    hard_cases: list[str] = Field(default_factory=list)
    transcript: Transcript

    def all_fact_ids(self) -> list[str]:
        ids: list[str] = []
        for group in (
            self.conditions,
            self.medications,
            self.allergies,
            self.findings,
            self.vitals,
            self.family_history,
        ):
            ids.extend(f.fact_id for f in group)
        ids.append(self.follow_up.fact_id)
        return ids

    def evidence_turns(self, fact_id: str) -> list[int]:
        return [t.turn_id for t in self.transcript.turns if fact_id in t.fact_ids]
