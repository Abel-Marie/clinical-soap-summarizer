"""Graders: ROUGE-1/2/L, entity recall, ground-truth fact coverage, and a ground-truth audit of
critical errors in a note.

ROUGE is implemented here (lower-cased alphanumeric tokens, no stemming, F1 of n-gram / LCS
overlap) rather than via ``rouge-score`` to avoid an NLTK dependency; numbers will differ slightly
from ``rouge-score`` with stemming enabled.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.extract.clinical_ner import (
    ClinicalExtractor,
    Extraction,
    MedMention,
)
from clinical_soap_summarizer.generate.schema import SOAPNote

_TOKEN = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")


# --------------------------------------------------------------------------- ROUGE
@dataclass(frozen=True)
class Score:
    precision: float
    recall: float
    f1: float


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _prf(overlap: int, n_hyp: int, n_ref: int) -> Score:
    p = overlap / n_hyp if n_hyp else 0.0
    r = overlap / n_ref if n_ref else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return Score(p, r, f)


def rouge_n(reference: str, hypothesis: str, n: int) -> Score:
    ref, hyp = tokenize(reference), tokenize(hypothesis)
    ref_ngrams = Counter(tuple(ref[i : i + n]) for i in range(len(ref) - n + 1))
    hyp_ngrams = Counter(tuple(hyp[i : i + n]) for i in range(len(hyp) - n + 1))
    overlap = sum((ref_ngrams & hyp_ngrams).values())
    return _prf(overlap, sum(hyp_ngrams.values()), sum(ref_ngrams.values()))


def lcs_length(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b, start=1):
            cur.append(prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1]))
        prev = cur
    return prev[-1]


def rouge_l(reference: str, hypothesis: str) -> Score:
    ref, hyp = tokenize(reference), tokenize(hypothesis)
    return _prf(lcs_length(ref, hyp), len(hyp), len(ref))


# --------------------------------------------------------------------------- entities
def entity_sets(ex: Extraction) -> dict[str, set[tuple[object, ...]]]:
    return {
        "medications": {(m.generic,) for m in ex.medications},
        "allergies": {(a.substance,) for a in ex.allergies if not a.negated},
        "findings": {(f.concept, f.negated) for f in ex.findings if f.asserted},
        "vitals": {(v.kind, v.value, v.value2) for v in ex.vitals},
    }


def entity_recall(reference: Extraction, generated: Extraction) -> dict[str, tuple[int, int]]:
    ref, gen = entity_sets(reference), entity_sets(generated)
    return {k: (len(ref[k] & gen[k]), len(ref[k])) for k in ref}


# --------------------------------------------------------------------------- fact coverage
@dataclass
class Coverage:
    covered: Counter[str] = field(default_factory=Counter)
    total: Counter[str] = field(default_factory=Counter)
    misses: list[tuple[str, str]] = field(default_factory=list)

    def add(self, kind: str, ok: bool, fact_id: str) -> None:
        self.total[kind] += 1
        if ok:
            self.covered[kind] += 1
        else:
            self.misses.append((kind, fact_id))

    def merge(self, other: Coverage) -> None:
        self.covered.update(other.covered)
        self.total.update(other.total)
        self.misses.extend(other.misses)


def _canonical_condition(extractor: ClinicalExtractor, name: str) -> str | None:
    found = extractor.extract_text(name, 0).conditions
    return found[0].name if found else None


def _canonical_family(extractor: ClinicalExtractor, concept: str) -> str:
    ex = extractor.extract_text(concept, 0)
    if ex.findings:
        return ex.findings[0].concept
    if ex.conditions:
        return ex.conditions[0].name
    return concept


def fact_coverage(
    enc: Encounter, note: SOAPNote, nx: Extraction, extractor: ClinicalExtractor
) -> Coverage:
    """Score a note against simulator ground truth.

    medication_mentioned: generic name present anywhere.
    medication_correct:   for stop facts, a plan 'stop'; otherwise a plan statement with the right
                          action, strength, unit and frequency (or PRN).
    allergies, findings (concept + polarity + laterality if lateral), vitals (exact value),
    conditions (canonical name), family history, follow-up interval.
    """
    cov = Coverage()
    section_of = {st.statement_id: name for name, st in note.statements()}
    meds: dict[str, list[MedMention]] = {}
    for m in nx.medications:
        meds.setdefault(m.generic, []).append(m)
    for f in enc.medications:
        mentions = meds.get(f.generic, [])
        cov.add("medication_mentioned", bool(mentions), f.fact_id)
        plan = [m for m in mentions if section_of.get(str(m.source)) == "plan" and m.action]
        if f.action == "stop":
            ok = any(m.action == "stop" for m in plan)
        else:
            ok = any(
                m.action == f.action
                and m.strength == f.strength
                and m.unit == f.unit
                and (m.frequency == f.frequency if f.frequency else m.prn)
                for m in plan
            )
        cov.add("medication_correct", ok, f.fact_id)

    allergies = {a.substance for a in nx.allergies if not a.negated}
    for a in enc.allergies:
        cov.add("allergies", a.substance in allergies, a.fact_id)
    if enc.nkda:
        cov.add("allergies", bool(nx.nkda_sources) and not allergies, f"{enc.encounter_id}-NKDA")

    asserted = [x for x in nx.findings if x.asserted]
    for fd in enc.findings:
        ok = any(
            x.concept == fd.concept
            and x.negated == (not fd.present)
            and (fd.laterality is None or x.laterality == fd.laterality)
            for x in asserted
        )
        cov.add("findings_present" if fd.present else "findings_negated", ok, fd.fact_id)

    for v in enc.vitals:
        ok = any(
            x.kind == v.kind and x.value == v.value and (v.value2 is None or x.value2 == v.value2)
            for x in nx.vitals
        )
        cov.add("vitals", ok, v.fact_id)

    note_conditions = {c.name for c in nx.conditions if not c.family}
    for c in enc.conditions:
        canon = _canonical_condition(extractor, c.name)
        cov.add("conditions", canon is not None and canon in note_conditions, c.fact_id)

    family = {x.concept for x in nx.findings if x.family} | {
        c.name for c in nx.conditions if c.family
    }
    for fh in enc.family_history:
        cov.add("family_history", _canonical_family(extractor, fh.concept) in family, fh.fact_id)

    fu = enc.follow_up
    cov.add(
        "follow_up",
        any(
            x.amount == fu.amount and x.period.rstrip("s") == fu.period.rstrip("s")
            for x in nx.follow_ups
        ),
        fu.fact_id,
    )
    return cov


# --------------------------------------------------------------------------- GT error audit
def critical_errors(enc: Encounter, note: SOAPNote, nx: Extraction) -> list[str]:
    """Errors of the kinds the critical rules target, judged against *ground truth* (not the
    transcript extractor): missing / unsupported / wrong-action / wrong-dose medication, missing
    allergy, flipped finding polarity."""
    errors: list[str] = []
    section_of = {st.statement_id: name for name, st in note.statements()}
    truth = {m.generic: m for m in enc.medications}
    note_meds: dict[str, list[MedMention]] = {}
    for m in nx.medications:
        note_meds.setdefault(m.generic, []).append(m)
    for g, f in truth.items():
        ms = note_meds.get(g)
        if not ms:
            errors.append(f"missing medication {g}")
            continue
        plan = [m for m in ms if section_of.get(str(m.source)) == "plan" and m.action]
        if plan and plan[-1].action != f.action:
            errors.append(f"wrong action for {g}")
        valid = {f.strength, f.previous_strength} - {None}
        for m in ms:
            if m.strength is not None and m.strength not in valid:
                errors.append(f"wrong strength for {g}")
                break
    for g in note_meds:
        if g not in truth:
            errors.append(f"unsupported medication {g}")
    allergies = {a.substance for a in nx.allergies if not a.negated}
    for a in enc.allergies:
        if a.substance not in allergies:
            errors.append(f"missing allergy {a.substance}")
    polarity = {fd.concept: fd.present for fd in enc.findings}
    for x in nx.findings:
        if x.asserted and x.concept in polarity and polarity[x.concept] == x.negated:
            errors.append(f"flipped finding {x.concept}")
    return sorted(set(errors))
