"""Gold reference notes rendered directly from simulator ground truth.

Used as (1) the ROUGE / entity-recall reference and (2) the clean base notes for the
error-injection benchmark. Evidence turn IDs come from the simulator's fact → turn mapping, so a
reference note is correct by construction — any checklist flag on it is a false positive.
"""

from __future__ import annotations

from clinical_soap_summarizer.data.schema import Encounter, MedicationFact
from clinical_soap_summarizer.generate.phrasing import (
    cap,
    change_phrase,
    finding_phrase,
    follow_up_phrase,
    join_list,
    med_phrase,
)
from clinical_soap_summarizer.generate.schema import NoteHeader, Section, SOAPNote

VERB = {"start": "Start", "continue": "Continue", "stop": "Stop"}


def header_for(enc: Encounter) -> NoteHeader:
    h = enc.header
    return NoteHeader(patient_name=h.name, dob=h.dob, mrn=h.mrn, encounter_date=h.encounter_date)


def _med_current(m: MedicationFact) -> str:
    strength = m.previous_strength if m.previous_strength is not None else m.strength
    return med_phrase(m.generic, strength, m.unit, m.route, m.frequency, m.prn)


def _med_plan(m: MedicationFact, fu: str) -> str:
    if m.action in {"increase", "decrease"}:
        core = change_phrase(
            m.action.capitalize(),
            m.generic,
            m.previous_strength,
            m.strength,
            m.unit,
            m.route,
            m.frequency,
        )
    elif m.action == "stop":
        core = f"Stop {m.generic}"
    else:
        core = f"{VERB[m.action]} {med_phrase(m.generic, m.strength, m.unit, m.route, m.frequency, m.prn)}"
    return f"{core}; {fu}."


def render_reference(enc: Encounter) -> SOAPNote:
    ev = enc.evidence_turns
    s: dict[Section, list[tuple[str, list[int]]]] = {
        "subjective": [],
        "objective": [],
        "assessment": [],
        "plan": [],
    }

    history = [f for f in enc.findings if f.source == "history"]
    for f in [f for f in history if f.present]:
        s["subjective"].append(
            (f"Reports {finding_phrase(f.concept, f.laterality)}.", ev(f.fact_id))
        )
    negs = [f for f in history if not f.present]
    if negs:
        s["subjective"].append(
            (
                f"Denies {join_list([finding_phrase(f.concept, f.laterality) for f in negs])}.",
                [t for f in negs for t in ev(f.fact_id)],
            )
        )
    if enc.nkda:
        turns = enc.transcript.turns
        questions = [
            t.turn_id for t in turns if "allerg" in t.text.lower() and t.text.rstrip().endswith("?")
        ]
        allergy_turns = [*questions, *[q + 1 for q in questions if q < len(turns)]]
        s["subjective"].append(("No known drug allergies.", allergy_turns))
    else:
        parts = []
        for a in enc.allergies:
            reaction = (a.reaction or "").removeprefix("a ")
            label = f"possible {a.substance}" if a.uncertain else a.substance
            parts.append(f"{label} ({reaction})" if reaction else label)
        s["subjective"].append(
            (f"Allergies: {'; '.join(parts)}.", [t for a in enc.allergies for t in ev(a.fact_id)])
        )
    current = [m for m in enc.medications if m.action != "start"]
    if current:
        s["subjective"].append(
            (
                f"Current medications: {', '.join(_med_current(m) for m in current)}.",
                [t for m in current for t in ev(m.fact_id)],
            )
        )
    for fh in enc.family_history:
        s["subjective"].append(
            (f"Family history of {fh.concept} in {fh.relative}.", ev(fh.fact_id))
        )

    v = {x.kind: x for x in enc.vitals}
    if v:
        parts = []
        if "bp" in v:
            parts.append(f"BP {v['bp'].value:.0f}/{(v['bp'].value2 or 0):.0f}")
        if "hr" in v:
            parts.append(f"HR {v['hr'].value:.0f}")
        if "temp" in v:
            parts.append(f"Temp {v['temp'].value:.1f} F")
        if "spo2" in v:
            parts.append(f"SpO2 {v['spo2'].value:.0f}%")
        if "weight" in v:
            parts.append(f"Weight {v['weight'].value:.0f} lb")
        s["objective"].append(
            (", ".join(parts) + ".", [t for x in enc.vitals for t in ev(x.fact_id)])
        )
    exam = [f for f in enc.findings if f.source == "exam"]
    pos = [f for f in exam if f.present]
    neg = [f for f in exam if not f.present]
    if pos:
        s["objective"].append(
            (
                f"Exam: {join_list([finding_phrase(f.concept, f.laterality) for f in pos])}.",
                [t for f in pos for t in ev(f.fact_id)],
            )
        )
    if neg:
        s["objective"].append(
            (
                f"No {join_list([finding_phrase(f.concept, f.laterality) for f in neg], 'or')} on exam.",
                [t for f in neg for t in ev(f.fact_id)],
            )
        )

    for c in enc.conditions:
        text = f"{cap(c.name)}, stable." if c.chronic else f"{cap(c.name)}."
        s["assessment"].append((text, ev(c.fact_id)))

    fu_ev = ev(enc.follow_up.fact_id)
    fu = follow_up_phrase(enc.follow_up.amount, enc.follow_up.period)
    for m in enc.medications:
        s["plan"].append((_med_plan(m, fu), [*ev(m.fact_id), *fu_ev]))
    s["plan"].append((f"{cap(fu)}.", fu_ev))

    return SOAPNote.from_sections(
        enc.encounter_id, s, header=header_for(enc), generator="reference"
    )
