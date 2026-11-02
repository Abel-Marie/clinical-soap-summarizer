"""LLM structured-extraction path (optional, live API only).

Asks the model for medications, allergies, findings and vitals with the transcript turn IDs they
came from, validates the response against a Pydantic schema, and normalises it into the same
:class:`Extraction` type the rule-based extractor produces — so the checklist can consume either.

The rule-based extractor remains the default and is what the deterministic checklist uses; this
path exists for comparison and for recall on phrasing the lexicon does not cover.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from clinical_soap_summarizer.config import DEFAULT_MODEL
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract.clinical_ner import (
    AllergyMention,
    Extraction,
    FindingMention,
    MedMention,
    VitalMention,
    default_extractor,
)
from clinical_soap_summarizer.llm import MessagesClient, make_client, parse_structured


class LLMMedication(BaseModel):
    name: str
    strength: float | None = None
    unit: str | None = None
    frequency: str | None = Field(None, description="QD, BID, TID, QID, QHS, QWEEK or null")
    action: Literal["start", "stop", "continue", "increase", "decrease"] | None = None
    turn_ids: list[int]


class LLMAllergy(BaseModel):
    substance: str
    uncertain: bool = False
    turn_ids: list[int]


class LLMFinding(BaseModel):
    concept: str
    negated: bool
    laterality: Literal["left", "right", "bilateral"] | None = None
    turn_ids: list[int]


class LLMVital(BaseModel):
    kind: Literal["bp", "hr", "temp", "spo2", "weight"]
    value: float
    value2: float | None = None
    unit: str
    turn_ids: list[int]


class LLMExtractionResult(BaseModel):
    medications: list[LLMMedication]
    allergies: list[LLMAllergy]
    no_known_allergies: bool
    findings: list[LLMFinding]
    vitals: list[LLMVital]


SYSTEM_PROMPT = """You extract clinical entities from a doctor-patient conversation.
Each turn is prefixed with its turn ID in square brackets. Report only what was said; never infer.
For every entity, list the turn IDs that support it.
- medications: the drug as named, strength and unit, frequency code (QD, BID, TID, QID, QHS, QWEEK),
  and the action decided in the plan (start, stop, continue, increase, decrease) if any.
- allergies: substances the patient is allergic to; mark uncertain ones.
- findings: symptoms and exam findings about the patient, with negated=true when denied or absent.
  Exclude family history, hypotheticals and questions that were never answered.
- vitals: bp (value=systolic, value2=diastolic), hr, temp, spo2, weight, with units."""


class LLMExtractor:
    def __init__(
        self,
        client: MessagesClient | None = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 8000,
    ) -> None:
        self._client = client
        self.model = model
        self.max_tokens = max_tokens

    @property
    def client(self) -> MessagesClient:
        if self._client is None:
            self._client = make_client()
        return self._client

    def extract_raw(self, transcript: Transcript) -> LLMExtractionResult:
        return parse_structured(
            self.client,
            model=self.model,
            system=SYSTEM_PROMPT,
            user=transcript.render(),
            output_model=LLMExtractionResult,
            max_tokens=self.max_tokens,
        )

    def extract(self, transcript: Transcript) -> Extraction:
        return to_extraction(self.extract_raw(transcript))


def to_extraction(result: LLMExtractionResult) -> Extraction:
    """Normalise names through the same lexicon the rule-based extractor uses."""
    rules = default_extractor()
    out = Extraction()
    for m in result.medications:
        entry = rules.drugs.lookup(m.name)
        source = m.turn_ids[0] if m.turn_ids else -1
        out.medications.append(
            MedMention(
                generic=entry.generic if entry else m.name.lower(),
                rxcui=entry.rxcui if entry else None,
                surface=m.name,
                source=source,
                strength=m.strength,
                unit=m.unit,
                doses=((m.strength, m.unit),) if m.strength is not None and m.unit else (),
                frequency=m.frequency,
                action=m.action,
            )
        )
    for a in result.allergies:
        entry = rules.drugs.lookup(a.substance)
        substance = entry.generic if entry else a.substance.lower()
        found = rules.extract_text(f"Allergic to {a.substance}.", 0).allergies
        if found:
            substance = found[0].substance
        out.allergies.append(
            AllergyMention(
                substance=substance,
                surface=a.substance,
                source=a.turn_ids[0] if a.turn_ids else -1,
                uncertain=a.uncertain,
            )
        )
    if result.no_known_allergies:
        out.nkda_sources.append(-1)
    for f in result.findings:
        found_f = rules.extract_text(f.concept, 0).findings
        concept = found_f[0].concept if found_f else f.concept.lower()
        out.findings.append(
            FindingMention(
                concept=concept,
                surface=f.concept,
                source=f.turn_ids[0] if f.turn_ids else -1,
                negated=f.negated,
                laterality=f.laterality,
            )
        )
    for v in result.vitals:
        out.vitals.append(
            VitalMention(
                kind=v.kind,
                value=v.value,
                unit=v.unit,
                source=v.turn_ids[0] if v.turn_ids else -1,
                value2=v.value2,
            )
        )
    return out
