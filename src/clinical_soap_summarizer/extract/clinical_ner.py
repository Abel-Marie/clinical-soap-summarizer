"""Rule-based clinical entity extraction for transcripts and SOAP notes.

One extractor runs on both sides of the comparison (ADR 0002). It finds:

* medications — normalised generic + RxCUI via the drug lexicon, strength / unit (including
  "from X to Y" changes), frequency code, PRN, route, and the plan action
  (start / stop / continue / increase / decrease);
* allergies — drugs, drug classes and other allergens in an allergy context, plus NKDA;
* findings — symptom / exam concepts, including body-site combinations ("left knee ... swollen"
  → ``knee swelling``, laterality ``left``), each with ConText modifiers;
* conditions, vitals (BP, HR, temperature, SpO2, weight) and follow-up intervals.

Transcript extraction adds dialogue context the sentence-level pass cannot see: a bare "No." to
"Any fevers?" negates ``fever``; a patient answer after "Any drug allergies?" is an allergy
context; a dose stated in reply to "What dose of the metformin?" is attached to metformin.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from clinical_soap_summarizer.data.numbers import words_to_digits
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract import lexicon as lx
from clinical_soap_summarizer.extract.context import (
    ConText,
    Token,
    TriggerHit,
    char_to_token_span,
    tokenize,
)
from clinical_soap_summarizer.extract.sectionizer import split_sentences
from clinical_soap_summarizer.normalize.lexicon import DrugLexicon, DrugMatch, load_lexicon

SourceId = int | str


# ----------------------------------------------------------------------------- mentions
@dataclass
class MedMention:
    generic: str
    rxcui: str | None
    surface: str
    source: SourceId
    strength: float | None = None
    unit: str | None = None
    previous_strength: float | None = None
    doses: tuple[tuple[float, str], ...] = ()
    frequency: str | None = None
    prn: bool = False
    route: str | None = None
    action: str | None = None
    speaker: str | None = None
    sentence: str = ""
    carried: bool = False


@dataclass
class AllergyMention:
    substance: str
    surface: str
    source: SourceId
    uncertain: bool = False
    negated: bool = False


@dataclass
class FindingMention:
    concept: str
    surface: str
    source: SourceId
    negated: bool = False
    uncertain: bool = False
    hypothetical: bool = False
    historical: bool = False
    family: bool = False
    questioned: bool = False
    laterality: str | None = None
    derived_from: SourceId | None = None

    @property
    def asserted(self) -> bool:
        """True if this is a statement about the patient now (not a question, hypothetical,
        historical, or family-history mention)."""
        return not (self.hypothetical or self.historical or self.family or self.questioned)


@dataclass
class ConditionMention:
    name: str
    surface: str
    source: SourceId
    negated: bool = False
    family: bool = False
    laterality: str | None = None


@dataclass
class VitalMention:
    kind: str
    value: float
    unit: str
    source: SourceId
    value2: float | None = None


@dataclass
class FollowUpMention:
    amount: int
    period: str
    source: SourceId


@dataclass
class OrphanDose:
    strength: float
    unit: str
    doses: tuple[tuple[float, str], ...]
    frequency: str | None
    prn: bool
    source: SourceId


@dataclass
class Extraction:
    medications: list[MedMention] = field(default_factory=list)
    allergies: list[AllergyMention] = field(default_factory=list)
    findings: list[FindingMention] = field(default_factory=list)
    conditions: list[ConditionMention] = field(default_factory=list)
    vitals: list[VitalMention] = field(default_factory=list)
    follow_ups: list[FollowUpMention] = field(default_factory=list)
    nkda_sources: list[SourceId] = field(default_factory=list)
    orphan_doses: list[OrphanDose] = field(default_factory=list)

    def extend(self, other: Extraction) -> None:
        self.medications.extend(other.medications)
        self.allergies.extend(other.allergies)
        self.findings.extend(other.findings)
        self.conditions.extend(other.conditions)
        self.vitals.extend(other.vitals)
        self.follow_ups.extend(other.follow_ups)
        self.nkda_sources.extend(other.nkda_sources)
        self.orphan_doses.extend(other.orphan_doses)

    def for_source(self, source: SourceId) -> Extraction:
        return Extraction(
            medications=[m for m in self.medications if m.source == source],
            allergies=[a for a in self.allergies if a.source == source],
            findings=[f for f in self.findings if f.source == source],
            conditions=[c for c in self.conditions if c.source == source],
            vitals=[v for v in self.vitals if v.source == source],
            follow_ups=[f for f in self.follow_ups if f.source == source],
            nkda_sources=[s for s in self.nkda_sources if s == source],
        )

    def concepts(self) -> set[str]:
        """Every normalised clinical concept mentioned (used for evidence-link checks)."""
        out: set[str] = set()
        out |= {f"med:{m.generic}" for m in self.medications}
        out |= {f"allergy:{a.substance}" for a in self.allergies}
        out |= {f"finding:{f.concept}" for f in self.findings}
        out |= {f"condition:{c.name}" for c in self.conditions}
        out |= {f"vital:{v.kind}" for v in self.vitals}
        out |= {"follow_up" for _ in self.follow_ups}
        out |= {"nkda" for _ in self.nkda_sources}
        return out

    def is_empty(self) -> bool:
        return not self.concepts()


# ----------------------------------------------------------------------------- regexes
def _alternation(surfaces: Iterable[str]) -> str:
    keys = sorted({s.lower() for s in surfaces}, key=len, reverse=True)
    return "|".join(r"[\s-]+".join(re.escape(p) for p in k.split()) for k in keys)


def _surface_key(surface: str) -> str:
    return re.sub(r"[\s-]+", " ", surface.lower().strip())


def _inverse(table: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {_surface_key(s): canon for canon, surfaces in table.items() for s in surfaces}


_FINDING_OF = _inverse(lx.FINDINGS)
_SITE_OF = _inverse(lx.SITES)
_HEAD_OF = _inverse(lx.HEADS)
_CONDITION_OF = _inverse(lx.CONDITIONS)
_ALLERGEN_OF = _inverse(lx.ALLERGENS)

_B = r"(?<![\w-])"
_E = r"(?![\w-])"
FINDING_RE = re.compile(rf"{_B}(?:{_alternation(_FINDING_OF)}){_E}", re.IGNORECASE)
SITE_RE = re.compile(rf"{_B}(?:{_alternation(_SITE_OF)}){_E}", re.IGNORECASE)
HEAD_RE = re.compile(rf"{_B}(?:{_alternation(_HEAD_OF)}){_E}", re.IGNORECASE)
CONDITION_RE = re.compile(rf"{_B}(?:{_alternation(_CONDITION_OF)}){_E}", re.IGNORECASE)
ALLERGEN_RE = re.compile(rf"{_B}(?:{_alternation(_ALLERGEN_OF)}){_E}", re.IGNORECASE)

_UNIT_ALT = _alternation(lx.UNITS)
_NUM = r"\d+(?:\.\d+)?"
DOSE_RE = re.compile(rf"(?<![\w.])({_NUM})\s*({_UNIT_ALT})(?![\w])", re.IGNORECASE)
FROM_TO_RE = re.compile(
    rf"\bfrom\s+({_NUM})\s*(?:{_UNIT_ALT})?\s+(?:up\s+|down\s+)?to\s+({_NUM})\s*({_UNIT_ALT})(?![\w])",
    re.IGNORECASE,
)
FREQ_RES = [(re.compile(p, re.IGNORECASE), code) for p, code in lx.FREQUENCIES]
PRN_RE = re.compile(lx.PRN, re.IGNORECASE)
CORRECTION_RE = re.compile(lx.SELF_CORRECTION, re.IGNORECASE)
ROUTE_RES = [(re.compile(p, re.IGNORECASE), code) for p, code in lx.ROUTES]
ACTION_RES = [(re.compile(p, re.IGNORECASE), code) for p, code in lx.ACTIONS]
ALLERGY_CUE_RE = re.compile(lx.ALLERGY_CUE, re.IGNORECASE)
NKDA_RE = re.compile(lx.NKDA_CUE, re.IGNORECASE)
YES_RE = re.compile(lx.YES_PATTERN, re.IGNORECASE)
NO_RE = re.compile(lx.NO_PATTERN, re.IGNORECASE)
_FILLER_RE = re.compile(rf"^(?:(?:{'|'.join(lx.FILLER_WORDS)})\b[\s,.]*)+", re.IGNORECASE)

_VITAL_GAP = r"[^\d]{0,22}?"
VITAL_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "bp",
        re.compile(
            rf"\b(?:blood pressure|bp){_VITAL_GAP}(\d{{2,3}})\s*(?:/|over)\s*(\d{{2,3}})",
            re.IGNORECASE,
        ),
    ),
    (
        "hr",
        re.compile(rf"\b(?:heart rate|pulse|hr){_VITAL_GAP}(\d{{2,3}})(?![\d/])", re.IGNORECASE),
    ),
    (
        "temp",
        re.compile(
            rf"\b(?:temperature|temp){_VITAL_GAP}(\d{{2,3}}(?:\.\d)?)\s*(?:degrees\s*)?(f|c|fahrenheit|celsius)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "spo2",
        re.compile(
            rf"\b(?:oxygen saturation|o2 sat(?:uration)?|spo2|sat(?:uration)?|oxygen){_VITAL_GAP}(\d{{2,3}})\s*(?:%|percent)",
            re.IGNORECASE,
        ),
    ),
    (
        "weight",
        re.compile(
            rf"\b(?:weight|weighs?|weighing|wt){_VITAL_GAP}(\d{{2,3}}(?:\.\d)?)\s*(lbs?|pounds|kg|kilograms|kilos)\b",
            re.IGNORECASE,
        ),
    ),
)
FOLLOWUP_RE = re.compile(
    rf"\b(?:come back|follow[\s-]?up|f/u|see you(?: back| again)?|return|recheck|reassess|re-evaluate|back)"
    rf"(?:\s+with\s+(?:me|us|primary care))?\s+in\s+({_NUM})\s+(day|week|month)s?\b",
    re.IGNORECASE,
)
_LATERALITY = {"left": "left", "right": "right", "bilateral": "bilateral", "both": "bilateral"}


def canonical_terms(text: str) -> set[str]:
    """Canonical names for every drug, finding and condition surface in ``text`` (no ConText):
    'Lipitor ... stuffy nose' -> {'atorvastatin', 'nasal congestion'}. Used for vocabulary
    normalisation by baselines, not by the checklist."""
    out = {d.generic for d in load_lexicon().find(text)}
    out |= {_FINDING_OF[_surface_key(m.group(0))] for m in FINDING_RE.finditer(text)}
    out |= {_CONDITION_OF[_surface_key(m.group(0))] for m in CONDITION_RE.finditer(text)}
    return out


def answer_polarity(text: str) -> str | None:
    """'yes' / 'no' for a patient answer that starts with one, else None."""
    t = _FILLER_RE.sub("", text.strip()).lstrip(" ,.")
    if NO_RE.match(t):
        return "no"
    if YES_RE.match(t):
        return "yes"
    return None


def _overlaps(a: tuple[int, int], spans: Iterable[tuple[int, int]]) -> bool:
    return any(a[0] < b[1] and b[0] < a[1] for b in spans)


def _laterality(tokens: list[Token], start_tok: int, end_tok: int, after: int = 4) -> str | None:
    """Laterality word just before the span (≤3 tokens) or shortly after it ("of the left knee",
    "on the right")."""
    for i in range(start_tok - 1, max(-1, start_tok - 4), -1):
        lat = _LATERALITY.get(tokens[i].text)
        if lat:
            return lat
        if tokens[i].text in {",", ";", "and", "or", "but", "no"}:
            break
    for i in range(end_tok, min(len(tokens), end_tok + after)):
        lat = _LATERALITY.get(tokens[i].text)
        if lat:
            return lat
        if tokens[i].text in {",", ";", "and", "or", "but"}:
            break
    return None


# ----------------------------------------------------------------------------- extractor
class ClinicalExtractor:
    def __init__(
        self,
        drugs: DrugLexicon | None = None,
        context: ConText | None = None,
        *,
        dialogue_context: bool = True,
    ) -> None:
        self.drugs = drugs or load_lexicon()
        self.context = context or ConText()
        # Ablation switch: False disables question/answer propagation in transcripts.
        self.dialogue_context = dialogue_context

    # ------------------------------------------------------------------ text
    def extract_text(
        self,
        text: str,
        source: SourceId,
        *,
        speaker: str | None = None,
        allergy_context: bool = False,
    ) -> Extraction:
        out = Extraction()
        normalized = words_to_digits(text)
        for sent in split_sentences(normalized):
            self._sentence(sent.text, source, speaker, allergy_context, out)
        return out

    def extract_statements(self, items: Iterable[tuple[SourceId, str]]) -> Extraction:
        out = Extraction()
        for source, text in items:
            out.extend(self.extract_text(text, source))
        return out

    # ------------------------------------------------------------ transcript
    def extract_transcript(self, transcript: Transcript) -> Extraction:
        out = Extraction()
        prev: tuple[int, str, Extraction] | None = None  # previous doctor turn
        for turn in transcript.turns:
            if turn.speaker == "doctor":
                ex = self.extract_text(turn.text, turn.turn_id, speaker="doctor")
                out.extend(ex)
                prev = (turn.turn_id, turn.text, ex)
                continue
            allergy_q = self.dialogue_context and bool(
                prev and "?" in prev[1] and re.search(r"allerg", prev[1], re.I)
            )
            ex = self.extract_text(
                turn.text, turn.turn_id, speaker="patient", allergy_context=allergy_q
            )
            if prev is not None and self.dialogue_context:
                self._apply_dialogue_context(turn.turn_id, turn.text, prev, ex, allergy_q)
            out.extend(ex)
            prev = None
        return out

    def _apply_dialogue_context(
        self,
        turn_id: int,
        text: str,
        prev: tuple[int, str, Extraction],
        ex: Extraction,
        allergy_q: bool,
    ) -> None:
        prev_id, _, prev_ex = prev
        polarity = answer_polarity(text)
        # 1. yes/no answers inherit the findings asked about
        if polarity:
            mentioned = {f.concept for f in ex.findings}
            for q in prev_ex.findings:
                if q.questioned and q.concept not in mentioned:
                    ex.findings.append(
                        FindingMention(
                            concept=q.concept,
                            surface=q.surface,
                            source=turn_id,
                            negated=polarity == "no",
                            laterality=q.laterality,
                            derived_from=prev_id,
                        )
                    )
                    mentioned.add(q.concept)
        # 2. "Any drug allergies?" -> "No." / "None that I know of."
        if (
            allergy_q
            and not ex.allergies
            and (polarity == "no" or NKDA_RE.search(text))
            and turn_id not in ex.nkda_sources
        ):
            ex.nkda_sources.append(turn_id)
        # 3. dose stated in reply to a question about exactly one drug
        asked = {m.generic: m for m in prev_ex.medications}
        if len(asked) == 1 and not ex.medications and ex.orphan_doses:
            q_med = next(iter(asked.values()))
            od = ex.orphan_doses[0]
            ex.medications.append(
                MedMention(
                    generic=q_med.generic,
                    rxcui=q_med.rxcui,
                    surface=q_med.surface,
                    source=turn_id,
                    strength=od.strength,
                    unit=od.unit,
                    doses=od.doses,
                    frequency=od.frequency,
                    prn=od.prn,
                    speaker="patient",
                    sentence=text,
                    carried=True,
                )
            )

    # -------------------------------------------------------------- sentence
    def _sentence(
        self,
        s: str,
        source: SourceId,
        speaker: str | None,
        allergy_context: bool,
        out: Extraction,
    ) -> None:
        tokens = tokenize(s)
        hits = self.context.find_triggers(tokens)
        questioned = s.rstrip().endswith("?")
        drug_matches = self.drugs.find(s)
        drug_spans = [(d.start, d.end) for d in drug_matches]
        allergen_matches = [
            m for m in ALLERGEN_RE.finditer(s) if not _overlaps((m.start(), m.end()), drug_spans)
        ]
        has_cue = bool(ALLERGY_CUE_RE.search(s))
        nkda = bool(NKDA_RE.search(s))
        in_allergy = allergy_context or (
            has_cue and (bool(drug_matches) or bool(allergen_matches) or nkda)
        )

        meds: list[DrugMatch] = []
        if in_allergy:
            if nkda:
                out.nkda_sources.append(source)
            for d in drug_matches:
                before = s[: d.start]
                if any(rx.search(before) for rx, _ in ACTION_RES):
                    meds.append(d)  # "start azithromycin given penicillin allergy"
                    continue
                self._allergy(d.generic, d.surface, d.start, d.end, tokens, hits, source, out)
            for m in allergen_matches:
                substance = _ALLERGEN_OF[_surface_key(m.group(0))]
                self._allergy(substance, m.group(0), m.start(), m.end(), tokens, hits, source, out)
        else:
            meds = drug_matches

        self._medications(s, meds, source, speaker, out)
        self._vitals(s, source, out)
        for m in FOLLOWUP_RE.finditer(s):
            out.follow_ups.append(
                FollowUpMention(int(float(m.group(1))), m.group(2).lower() + "s", source)
            )
        if in_allergy:
            return  # findings in an allergy sentence are reactions, not current findings
        consumed = self._findings(s, tokens, hits, source, questioned, drug_spans, out)
        self._conditions(s, tokens, hits, source, consumed, out)

    def _allergy(
        self,
        substance: str,
        surface: str,
        start: int,
        end: int,
        tokens: list[Token],
        hits: list[TriggerHit],
        source: SourceId,
        out: Extraction,
    ) -> None:
        ts, te = char_to_token_span(tokens, start, end)
        mods = self.context.modifiers(tokens, hits, ts, te)
        out.allergies.append(
            AllergyMention(
                substance=substance,
                surface=surface,
                source=source,
                uncertain=mods.uncertain,
                negated=mods.negated and not mods.uncertain,
            )
        )

    def _medications(
        self,
        s: str,
        meds: list[DrugMatch],
        source: SourceId,
        speaker: str | None,
        out: Extraction,
    ) -> None:
        if not meds:
            doses = _doses(s)
            if doses:
                out.orphan_doses.append(
                    OrphanDose(
                        strength=doses[0][0],
                        unit=doses[0][1],
                        doses=tuple(doses),
                        frequency=_frequency(s),
                        prn=bool(PRN_RE.search(s)),
                        source=source,
                    )
                )
            return
        meds = sorted(meds, key=lambda d: d.start)
        for i, d in enumerate(meds):
            seg_end = meds[i + 1].start if i + 1 < len(meds) else len(s)
            seg = s[d.end : seg_end]
            pre = s[meds[i - 1].end if i else 0 : d.start]
            mention = MedMention(
                generic=d.generic,
                rxcui=d.rxcui,
                surface=d.surface,
                source=source,
                speaker=speaker,
                sentence=s,
            )
            ft = FROM_TO_RE.search(seg)
            doses = _doses(seg)
            if ft:
                unit = lx.UNITS[ft.group(3).lower()]
                mention.previous_strength = float(ft.group(1))
                mention.strength, mention.unit = float(ft.group(2)), unit
                mention.doses = ((float(ft.group(1)), unit), (float(ft.group(2)), unit))
            elif doses:
                mention.strength, mention.unit = doses[0]
                mention.doses = tuple(doses)
            mention.frequency = _frequency(seg)
            mention.prn = bool(PRN_RE.search(seg))
            mention.route = next((code for rx, code in ROUTE_RES if rx.search(seg)), None)
            mention.action = _action(pre, seg)
            out.medications.append(mention)

    def _findings(
        self,
        s: str,
        tokens: list[Token],
        hits: list[TriggerHit],
        source: SourceId,
        questioned: bool,
        blocked: list[tuple[int, int]],
        out: Extraction,
    ) -> list[tuple[int, int]]:
        consumed: list[tuple[int, int]] = list(blocked)
        seen: set[str] = set()
        targets: list[tuple[str, str, tuple[int, int], tuple[int, int]]] = []
        for m in FINDING_RE.finditer(s):
            span = (m.start(), m.end())
            if _overlaps(span, consumed):
                continue
            consumed.append(span)
            targets.append((_FINDING_OF[_surface_key(m.group(0))], m.group(0), span, span))
        sites = [
            (_SITE_OF[_surface_key(m.group(0))], (m.start(), m.end()))
            for m in SITE_RE.finditer(s)
            if not _overlaps((m.start(), m.end()), consumed)
        ]
        for m in HEAD_RE.finditer(s):
            span = (m.start(), m.end())
            if _overlaps(span, consumed):
                continue
            head = _HEAD_OF[_surface_key(m.group(0))]
            if sites:
                site, site_span = min(sites, key=lambda x: abs(x[1][0] - span[0]))
                targets.append((f"{site} {head}", m.group(0), span, site_span))
            else:
                targets.append((head, m.group(0), span, span))
            consumed.append(span)
        for concept, surface, span, lat_span in targets:
            ts, te = char_to_token_span(tokens, *span)
            mods = self.context.modifiers(tokens, hits, ts, te)
            ls, le = char_to_token_span(tokens, *lat_span)
            key = f"{concept}|{mods.negated}"
            if key in seen:
                continue
            seen.add(key)
            out.findings.append(
                FindingMention(
                    concept=concept,
                    surface=surface,
                    source=source,
                    negated=mods.negated,
                    uncertain=mods.uncertain,
                    hypothetical=mods.hypothetical,
                    historical=mods.historical,
                    family=mods.family,
                    questioned=questioned,
                    laterality=_laterality(tokens, ls, le),
                )
            )
        return consumed

    def _conditions(
        self,
        s: str,
        tokens: list[Token],
        hits: list[TriggerHit],
        source: SourceId,
        consumed: list[tuple[int, int]],
        out: Extraction,
    ) -> None:
        seen: set[str] = set()
        for m in CONDITION_RE.finditer(s):
            span = (m.start(), m.end())
            if _overlaps(span, consumed):
                continue
            name = _CONDITION_OF[_surface_key(m.group(0))]
            if name in seen:
                continue
            seen.add(name)
            ts, te = char_to_token_span(tokens, *span)
            mods = self.context.modifiers(tokens, hits, ts, te)
            out.conditions.append(
                ConditionMention(
                    name=name,
                    surface=m.group(0),
                    source=source,
                    negated=mods.negated,
                    family=mods.family,
                    laterality=_laterality(tokens, ts, te, after=5),
                )
            )

    def _vitals(self, s: str, source: SourceId, out: Extraction) -> None:
        for kind, rx in VITAL_RES:
            for m in rx.finditer(s):
                if kind == "bp":
                    out.vitals.append(
                        VitalMention("bp", float(m.group(1)), "mmHg", source, float(m.group(2)))
                    )
                elif kind == "temp":
                    value = float(m.group(1))
                    raw_unit = (m.group(2) or "").lower()
                    unit = "C" if raw_unit.startswith("c") or (not raw_unit and value < 45) else "F"
                    out.vitals.append(VitalMention("temp", value, unit, source))
                elif kind == "weight":
                    unit = "kg" if m.group(2).lower().startswith("k") else "lb"
                    out.vitals.append(VitalMention("weight", float(m.group(1)), unit, source))
                elif kind == "spo2":
                    out.vitals.append(VitalMention("spo2", float(m.group(1)), "%", source))
                else:
                    out.vitals.append(VitalMention("hr", float(m.group(1)), "bpm", source))


def _doses(text: str) -> list[tuple[float, str]]:
    """All doses in ``text``; if the speaker corrects themselves ("20 mg, no wait, 40 mg"), doses
    before the last correction cue are dropped as long as one follows it."""
    found = [
        (m.start(), float(m.group(1)), lx.UNITS[m.group(2).lower()]) for m in DOSE_RE.finditer(text)
    ]
    cues = [m.end() for m in CORRECTION_RE.finditer(text)]
    if cues and any(pos > cues[-1] for pos, _, _ in found):
        found = [d for d in found if d[0] > cues[-1]]
    return [(value, unit) for _, value, unit in found]


def _frequency(text: str) -> str | None:
    for rx, code in FREQ_RES:
        if rx.search(text):
            return code
    return None


def _action(pre: str, seg: str) -> str | None:
    best: tuple[int, str] | None = None
    for rx, code in ACTION_RES:
        for m in rx.finditer(pre):
            if best is None or m.start() > best[0]:
                best = (m.start(), code)
    if best:
        return best[1]
    first: tuple[int, str] | None = None
    for rx, code in ACTION_RES:
        hit = rx.search(seg)
        if hit and (first is None or hit.start() < first[0]):
            first = (hit.start(), code)
    return first[1] if first else None


@lru_cache
def default_extractor() -> ClinicalExtractor:
    return ClinicalExtractor()


def extract_transcript(transcript: Transcript) -> Extraction:
    return default_extractor().extract_transcript(transcript)


def extract_text(text: str, source: SourceId = 0) -> Extraction:
    return default_extractor().extract_text(text, source)
