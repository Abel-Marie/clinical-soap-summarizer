"""Structured SOAP note generators.

* :class:`TemplateSOAPGenerator` — deterministic, offline. It reads the transcript with the
  rule-based extractor and writes statements from paraphrase templates. To behave less like an
  oracle it (a) picks among paraphrases, (b) drops some low-salience content with seeded
  probabilities, as summarisers do, and (c) inherits every extraction error (unknown brand names,
  doses from self-corrections, plan actions that were never stated). It never sees ground truth.
* :class:`AnthropicSOAPGenerator` — live, optional. Sends numbered turns to the Messages API and
  validates the response against a Pydantic schema. Used only with ``ANTHROPIC_API_KEY`` set.

Both return a :class:`SOAPNote` whose statements carry ``evidence_turn_ids``.
"""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, Field

from clinical_soap_summarizer.config import DEFAULT_MODEL
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract.clinical_ner import (
    ClinicalExtractor,
    FindingMention,
    MedMention,
    VitalMention,
    default_extractor,
)
from clinical_soap_summarizer.generate.phrasing import (
    cap,
    change_phrase,
    finding_phrase,
    follow_up_phrase,
    join_list,
    med_phrase,
)
from clinical_soap_summarizer.generate.prompts import SOAP_SYSTEM_PROMPT
from clinical_soap_summarizer.generate.schema import NoteHeader, Section, SOAPNote
from clinical_soap_summarizer.llm import MessagesClient, make_client, parse_structured


class SOAPGenerator(Protocol):
    name: str

    def generate(self, transcript: Transcript, header: NoteHeader | None = None) -> SOAPNote: ...


@dataclass(frozen=True)
class OmissionRates:
    """Probability that the template generator leaves an item out of the note."""

    denied_symptom: float = 0.12
    secondary_symptom: float = 0.04
    exam_finding: float = 0.06
    medication: float = 0.02
    allergy: float = 0.02
    family_history: float = 0.25


ACTION_VERBS = {
    "start": ("Start", "Begin", "Initiate"),
    "continue": ("Continue", "Continue current"),
    "stop": ("Stop", "Discontinue"),
    "increase": ("Increase",),
    "decrease": ("Decrease", "Reduce"),
}
_DX_RE = re.compile(r"\b(?:this is|consistent with|likely)\s+(.+?)[.?!]?$", re.IGNORECASE)
_RELATIVE_RE = re.compile(r"\bmy (mother|father|mom|dad|brother|sister)\b", re.IGNORECASE)
_RELATIVE = {"mom": "mother", "dad": "father"}


@dataclass
class _Med:
    generic: str
    first: MedMention
    mentions: list[MedMention]

    def current(self) -> MedMention | None:
        for m in self.mentions:
            if m.strength is not None and m.action is None:
                return m
        return next((m for m in self.mentions if m.strength is not None), None)

    def plan(self) -> MedMention | None:
        acted = [m for m in self.mentions if m.action]
        return acted[-1] if acted else None


class TemplateSOAPGenerator:
    name = "template-v1"

    def __init__(
        self,
        extractor: ClinicalExtractor | None = None,
        omission: OmissionRates | None = None,
        seed: int = 0,
    ) -> None:
        self.extractor = extractor or default_extractor()
        self.omission = omission or OmissionRates()
        self.seed = seed

    def _rng(self, encounter_id: str) -> random.Random:
        digest = hashlib.sha256(f"{self.seed}:{encounter_id}".encode()).hexdigest()
        return random.Random(int(digest[:16], 16))

    def generate(self, transcript: Transcript, header: NoteHeader | None = None) -> SOAPNote:
        rng = self._rng(transcript.encounter_id)
        ex = self.extractor.extract_transcript(transcript)
        speaker: dict[int | str, str] = {t.turn_id: t.speaker for t in transcript.turns}
        text_of: dict[int | str, str] = {t.turn_id: t.text for t in transcript.turns}
        s: dict[Section, list[tuple[str, list[int]]]] = {
            "subjective": [],
            "objective": [],
            "assessment": [],
            "plan": [],
        }
        om = self.omission

        # ---------------------------------------------------------- findings
        history: dict[str, list[FindingMention]] = {}
        exam: dict[str, list[FindingMention]] = {}
        hypothetical: list[FindingMention] = []
        for f in ex.findings:
            if f.hypothetical and speaker.get(f.source) == "doctor":
                hypothetical.append(f)
            if not f.asserted:
                continue
            is_exam = speaker.get(f.source) == "doctor" and f.derived_from is None
            (exam if is_exam else history).setdefault(f.concept, []).append(f)

        def merged(ms: list[FindingMention]) -> tuple[bool, str | None, list[int]]:
            negated = ms[-1].negated
            lat = next((m.laterality for m in ms if m.laterality), None)
            turns = [int(m.source) for m in ms] + [
                int(m.derived_from) for m in ms if m.derived_from is not None
            ]
            return negated, lat, turns

        positives = [(c, *merged(ms)) for c, ms in history.items() if not merged(ms)[0]]
        negatives = [(c, *merged(ms)) for c, ms in history.items() if merged(ms)[0]]
        for i, (concept, _, lat, turns) in enumerate(positives):
            if i > 0 and rng.random() < om.secondary_symptom:
                continue
            verb = (
                "Presents with" if i == 0 else rng.choice(("Reports", "Also reports", "Endorses"))
            )
            s["subjective"].append((f"{verb} {finding_phrase(concept, lat)}.", turns))
        kept_neg = [n for n in negatives if rng.random() >= om.denied_symptom]
        if kept_neg:
            lead = rng.choice(("Denies", "Denies", "Negative for"))
            phrases = [finding_phrase(c, lat) for c, _, lat, _ in kept_neg]
            s["subjective"].append(
                (f"{lead} {join_list(phrases)}.", [t for *_, turns in kept_neg for t in turns])
            )

        # ---------------------------------------------------------- allergies
        allergies: dict[str, tuple[bool, list[int]]] = {}
        for a in ex.allergies:
            if a.negated:
                continue
            unc, turns = allergies.get(a.substance, (a.uncertain, []))
            allergies[a.substance] = (unc and a.uncertain, [*turns, int(a.source)])
        kept_allergies = {k: v for k, v in allergies.items() if rng.random() >= om.allergy}
        if kept_allergies:
            parts = [f"possible {k}" if unc else k for k, (unc, _) in kept_allergies.items()]
            turns = [t for _, ts in kept_allergies.values() for t in ts]
            turns += [t - 1 for t in turns if speaker.get(t - 1) == "doctor"]
            s["subjective"].append((f"Allergies: {'; '.join(parts)}.", turns))
        elif ex.nkda_sources and not allergies:
            turns = [int(t) for t in ex.nkda_sources]
            turns += [t - 1 for t in turns if speaker.get(t - 1) == "doctor"]
            s["subjective"].append((rng.choice(("No known drug allergies.", "NKDA.")), turns))

        # ---------------------------------------------------------- medications
        meds: dict[str, _Med] = {}
        for mention in ex.medications:
            if mention.generic not in meds:
                meds[mention.generic] = _Med(mention.generic, mention, [])
            meds[mention.generic].mentions.append(mention)
        kept_meds = [med for med in meds.values() if rng.random() >= om.medication]

        def turns_of(med: _Med) -> list[int]:
            return [int(x.source) for x in med.mentions]

        current = [med for med in kept_meds if _action_of(med) != "start"]
        if current:
            phrases = []
            for med in current:
                cur = med.current() or med.first
                phrases.append(
                    med_phrase(
                        med.generic,
                        cur.strength,
                        cur.unit,
                        cur.route or _default_route(med),
                        _freq(med),
                        _prn(med),
                    )
                )
            s["subjective"].append(
                (
                    f"Current medications: {', '.join(phrases)}.",
                    [t for med in current for t in turns_of(med)],
                )
            )

        # ---------------------------------------------------------- family history
        for f in ex.findings:
            if f.family and rng.random() >= om.family_history:
                rel = _relative(text_of.get(int(f.source), ""))
                tail = f" in {rel}" if rel else ""
                s["subjective"].append((f"Family history of {f.concept}{tail}.", [int(f.source)]))
        for c in ex.conditions:
            if c.family and rng.random() >= om.family_history:
                rel = _relative(text_of.get(int(c.source), ""))
                tail = f" in {rel}" if rel else ""
                s["subjective"].append((f"Family history of {c.name}{tail}.", [int(c.source)]))

        # ---------------------------------------------------------- objective
        vitals: dict[str, VitalMention] = {}
        for v in ex.vitals:
            vitals.setdefault(v.kind, v)
        if vitals:
            parts = []
            if "bp" in vitals:
                parts.append(f"BP {vitals['bp'].value:.0f}/{(vitals['bp'].value2 or 0):.0f}")
            if "hr" in vitals:
                parts.append(f"HR {vitals['hr'].value:.0f}")
            if "temp" in vitals:
                parts.append(f"Temp {vitals['temp'].value:.1f} {vitals['temp'].unit}")
            if "spo2" in vitals:
                parts.append(f"SpO2 {vitals['spo2'].value:.0f}%")
            if "weight" in vitals:
                parts.append(f"Weight {vitals['weight'].value:.0f} {vitals['weight'].unit}")
            s["objective"].append(
                (", ".join(parts) + ".", sorted({int(v.source) for v in vitals.values()}))
            )
        exam_items = [(c, *merged(ms)) for c, ms in exam.items()]
        exam_items = [e for e in exam_items if rng.random() >= om.exam_finding]
        pos = [(c, lat, t) for c, neg, lat, t in exam_items if not neg]
        neg_ = [(c, lat, t) for c, neg, lat, t in exam_items if neg]
        if pos:
            s["objective"].append(
                (
                    f"Exam: {join_list([finding_phrase(c, lat) for c, lat, _ in pos])}.",
                    [x for *_, t in pos for x in t],
                )
            )
        if neg_:
            s["objective"].append(
                (
                    f"No {join_list([finding_phrase(c, lat) for c, lat, _ in neg_], 'or')} on exam.",
                    [x for *_, t in neg_ for x in t],
                )
            )

        # ---------------------------------------------------------- assessment
        seen_dx: set[str] = set()
        for c in ex.conditions:
            if c.family or c.negated or speaker.get(c.source) != "doctor":
                continue
            if c.name in seen_dx:
                continue
            seen_dx.add(c.name)
            sentence = text_of.get(int(c.source), "")
            dx = _DX_RE.search(sentence)
            if dx and c.surface.lower() in dx.group(1).lower():
                text = f"{cap(dx.group(1).strip())}."
            else:
                status = "well controlled" if "controlled" in sentence.lower() else "stable"
                text = f"{cap(c.name)}, {status}."
            s["assessment"].append((text, [int(c.source)]))

        # ---------------------------------------------------------- plan
        fu = ex.follow_ups[0] if ex.follow_ups else None
        fu_text = follow_up_phrase(fu.amount, fu.period) if fu else "follow up as needed"
        fu_turns = [int(fu.source)] if fu else []
        for med in kept_meds:
            plan = med.plan()
            action = plan.action if plan else "continue"
            verb = rng.choice(ACTION_VERBS[action or "continue"])
            ref = plan if plan and plan.strength is not None else (med.current() or med.first)
            freq = (plan.frequency if plan else None) or _freq(med)
            route = ref.route or _default_route(med)
            if action == "stop":
                core = f"{verb} {med.generic}"
            elif action in {"increase", "decrease"}:
                core = change_phrase(
                    verb,
                    med.generic,
                    plan.previous_strength if plan else None,
                    ref.strength,
                    ref.unit,
                    route,
                    freq,
                )
            else:
                core = f"{verb} {med_phrase(med.generic, ref.strength, ref.unit, route, freq, _prn(med))}"
            s["plan"].append((f"{core}; {fu_text}.", [*turns_of(med), *fu_turns]))
        if hypothetical:
            concepts = list(dict.fromkeys(f.concept for f in hypothetical))
            s["plan"].append(
                (
                    f"Return precautions: call or go to the ER if {join_list(concepts, 'or')} develops.",
                    sorted({int(f.source) for f in hypothetical}),
                )
            )
        if fu:
            s["plan"].append((f"{cap(fu_text)}.", fu_turns))

        return SOAPNote.from_sections(
            transcript.encounter_id, s, header=header, generator=self.name
        )


# Route when the conversation never states one: an LLM would infer these from the formulation.
DEFAULT_ROUTE = {"insulin glargine": "SC", "fluticasone": "INH", "albuterol": "INH"}


def _default_route(med: _Med) -> str:
    return DEFAULT_ROUTE.get(med.generic, "PO")


def _action_of(med: _Med) -> str | None:
    plan = med.plan()
    return plan.action if plan else None


def _freq(med: _Med) -> str | None:
    return next((m.frequency for m in reversed(med.mentions) if m.frequency), None)


def _prn(med: _Med) -> bool:
    return any(m.prn for m in med.mentions)


def _relative(text: str) -> str | None:
    m = _RELATIVE_RE.search(text)
    if not m:
        return None
    word = m.group(1).lower()
    return _RELATIVE.get(word, word)


# ----------------------------------------------------------------------------- live generator
class DraftStatement(BaseModel):
    text: str
    evidence_turn_ids: list[int] = Field(min_length=1)


class SOAPDraft(BaseModel):
    subjective: list[DraftStatement]
    objective: list[DraftStatement]
    assessment: list[DraftStatement]
    plan: list[DraftStatement]


class AnthropicSOAPGenerator:
    def __init__(
        self,
        client: MessagesClient | None = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 16000,
    ) -> None:
        self._client = client
        self.model = model
        self.max_tokens = max_tokens
        self.name = f"anthropic:{model}"

    @property
    def client(self) -> MessagesClient:
        if self._client is None:
            self._client = make_client()
        return self._client

    def generate(self, transcript: Transcript, header: NoteHeader | None = None) -> SOAPNote:
        draft = parse_structured(
            self.client,
            model=self.model,
            system=SOAP_SYSTEM_PROMPT,
            user=transcript.render(),
            output_model=SOAPDraft,
            max_tokens=self.max_tokens,
        )
        sections: dict[Section, list[tuple[str, list[int]]]] = {
            name: [(st.text, st.evidence_turn_ids) for st in getattr(draft, name)]
            for name in ("subjective", "objective", "assessment", "plan")
        }
        return SOAPNote.from_sections(
            transcript.encounter_id, sections, header=header, generator=self.name
        )


def get_generator(kind: str, *, model: str = DEFAULT_MODEL, seed: int = 0) -> SOAPGenerator:
    if kind == "anthropic":
        return AnthropicSOAPGenerator(model=model)
    if kind == "template":
        return TemplateSOAPGenerator(seed=seed)
    raise ValueError(f"unknown generator {kind!r}")
