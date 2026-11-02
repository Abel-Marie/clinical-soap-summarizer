"""Clinical error-injection benchmark.

Takes clean reference SOAP notes (rendered from simulator ground truth, so correct by
construction) and injects one clinically meaningful error per note by editing the note *text*,
the way a generator would get it wrong. Each corruption names the checklist rule that is
supposed to catch it.

The brief asks for "10 distinct corruption types" and then lists eleven; all eleven are
implemented:

| corruption              | expected rule     |
|-------------------------|-------------------|
| drop_medication         | MED-OMIT          |
| dose_10x                | DOSE-MISMATCH     |
| mg_mcg_swap             | DOSE-MISMATCH     |
| frequency_change        | DOSE-MISMATCH     |
| negation_flip           | NEGATION-FLIP     |
| laterality_flip         | LATERALITY        |
| hallucinated_medication | MED-UNSUPPORTED   |
| omit_allergy            | ALLERGY-OMIT      |
| allergy_conflict        | ALLERGY-CONFLICT  |
| vital_mutation          | VITALS-MISMATCH   |
| action_flip             | MED-ACTION        |

Default benchmark: 300 corrupted notes (spread evenly over the eleven types) + 100 untouched
clean notes, all seeded.
"""

from __future__ import annotations

import argparse
import random
import re
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import BaseModel

from clinical_soap_summarizer.config import get_settings
from clinical_soap_summarizer.data import load_encounters, simulate
from clinical_soap_summarizer.data.numbers import format_number
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.generate import SOAPNote, render_reference
from clinical_soap_summarizer.normalize import load_lexicon

EXPECTED_RULE: dict[str, str] = {
    "drop_medication": "MED-OMIT",
    "dose_10x": "DOSE-MISMATCH",
    "mg_mcg_swap": "DOSE-MISMATCH",
    "frequency_change": "DOSE-MISMATCH",
    "negation_flip": "NEGATION-FLIP",
    "laterality_flip": "LATERALITY",
    "hallucinated_medication": "MED-UNSUPPORTED",
    "omit_allergy": "ALLERGY-OMIT",
    "allergy_conflict": "ALLERGY-CONFLICT",
    "vital_mutation": "VITALS-MISMATCH",
    "action_flip": "MED-ACTION",
}
CORRUPTIONS = tuple(EXPECTED_RULE)

_DOSE = re.compile(r"\b(\d+(?:\.\d+)?) (mg|mcg)\b")
_FREQ = re.compile(r"\b(daily|BID|TID|QID|at bedtime)\b")
_FREQ_SWAP = {"daily": "BID", "BID": "TID", "TID": "daily", "QID": "BID", "at bedtime": "BID"}
_LAT = re.compile(r"\b(left|right)\b")
_PLAN_VERB = re.compile(r"^(Start|Continue|Stop|Increase|Decrease) ")
PENICILLIN_ALLERGENS = {"penicillin", "amoxicillin"}
HALLUCINATION_POOL = (
    ("omeprazole", "20 mg PO daily"),
    ("cetirizine", "10 mg PO daily"),
    ("metformin", "500 mg PO BID"),
    ("atorvastatin", "20 mg PO at bedtime"),
    ("sertraline", "50 mg PO daily"),
    ("furosemide", "20 mg PO daily"),
    ("gabapentin", "300 mg PO TID"),
)


class InjectedNote(BaseModel):
    note_id: str
    encounter_id: str
    corruption: str  # one of CORRUPTIONS, or "clean"
    expected_rule: str | None
    description: str
    target_statement_ids: list[str]
    note: SOAPNote


Edit = tuple[SOAPNote, str, list[str]]
Corruptor = Callable[[SOAPNote, Encounter, random.Random], Edit | None]


# ----------------------------------------------------------------------------- helpers
def _replace(note: SOAPNote, sid: str, text: str) -> SOAPNote:
    new = note.model_copy(deep=True)
    for _, st in new.statements():
        if st.statement_id == sid:
            st.text = text
    return new


def _drop(note: SOAPNote, sids: set[str]) -> SOAPNote:
    new = note.model_copy(deep=True)
    for name in ("subjective", "objective", "assessment", "plan"):
        setattr(new, name, [st for st in getattr(new, name) if st.statement_id not in sids])
    return new


def _add_plan(note: SOAPNote, text: str, evidence: list[int]) -> tuple[SOAPNote, str]:
    new = note.model_copy(deep=True)
    sid = f"P{len(new.plan) + 1}"
    new.plan.insert(
        0,
        new.plan[0].model_copy(
            update={"statement_id": sid, "text": text, "evidence_turn_ids": evidence}
        ),
    )
    return new, sid


def _follow_up_text(note: SOAPNote) -> str:
    for st in note.plan:
        m = re.search(r"follow up in \d+ \w+", st.text)
        if m:
            return m.group(0)
    return "follow up in 2 weeks"


def _plan_meds(note: SOAPNote) -> list[tuple[str, str, str]]:
    """(statement_id, verb, generic) for plan statements that start with a medication verb."""
    lexicon = load_lexicon()
    out = []
    for st in note.plan:
        verb = _PLAN_VERB.match(st.text)
        drugs = lexicon.find(st.text)
        if verb and drugs:
            out.append((st.statement_id, verb.group(1), drugs[0].surface))
    return out


# ----------------------------------------------------------------------------- corruptions
def drop_medication(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    meds = _plan_meds(note)
    if not meds:
        return None
    sid, _, generic = rng.choice(meds)
    new = _drop(note, {sid})
    for st in new.subjective:
        if st.text.startswith("Current medications:"):
            items = [
                i.strip()
                for i in st.text.removeprefix("Current medications:").rstrip(".").split(",")
            ]
            kept = [i for i in items if not i.startswith(generic + " ")]
            if kept != items:
                if kept:
                    new = _replace(new, st.statement_id, f"Current medications: {', '.join(kept)}.")
                else:
                    new = _drop(new, {st.statement_id})
    return new, f"removed {generic} from the note", [sid]


def _dose_statements(
    note: SOAPNote, units: Sequence[str] = ("mg", "mcg")
) -> list[tuple[str, re.Match[str]]]:
    out = []
    for _, st in note.statements():
        if st.text.startswith(("Start", "Continue", "Increase", "Decrease")):
            for m in _DOSE.finditer(st.text):
                if m.group(2) in units:
                    out.append((st.statement_id, m))
    return out


def dose_10x(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands = _dose_statements(note)
    if not cands:
        return None
    sid, m = rng.choice(cands)
    old = float(m.group(1))
    new_value = old * 10
    st = note.statement(sid)
    text = st.text[: m.start(1)] + format_number(new_value) + st.text[m.end(1) :]
    return (
        _replace(note, sid, text),
        f"{format_number(old)} -> {format_number(new_value)} {m.group(2)}",
        [sid],
    )


def mg_mcg_swap(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands = _dose_statements(note)
    if not cands:
        return None
    sid, m = rng.choice(cands)
    swapped = "mcg" if m.group(2) == "mg" else "mg"
    st = note.statement(sid)
    text = st.text[: m.start(2)] + swapped + st.text[m.end(2) :]
    return _replace(note, sid, text), f"{m.group(0)} -> {m.group(1)} {swapped}", [sid]


def frequency_change(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands = [
        (st.statement_id, m)
        for st in note.plan
        if st.text.startswith(("Start", "Continue", "Increase", "Decrease"))
        for m in [_FREQ.search(st.text)]
        if m
    ]
    if not cands:
        return None
    sid, m = rng.choice(cands)
    st = note.statement(sid)
    new_freq = _FREQ_SWAP[m.group(1)]
    text = st.text[: m.start()] + new_freq + st.text[m.end() :]
    return _replace(note, sid, text), f"{m.group(1)} -> {new_freq}", [sid]


def negation_flip(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands: list[tuple[str, str, str]] = []
    for _, st in note.statements():
        if st.text.startswith("Denies "):
            cands.append(
                (
                    st.statement_id,
                    "Reports " + st.text.removeprefix("Denies "),
                    "denied -> reported",
                )
            )
        elif st.text.startswith("Reports "):
            cands.append(
                (
                    st.statement_id,
                    "Denies " + st.text.removeprefix("Reports "),
                    "reported -> denied",
                )
            )
        elif st.text.startswith("No ") and st.text.endswith(" on exam."):
            body = st.text.removeprefix("No ").removesuffix(" on exam.").replace(" or ", " and ")
            cands.append((st.statement_id, f"Exam: {body}.", "absent exam finding -> present"))
        elif st.text.startswith("Exam: "):
            body = st.text.removeprefix("Exam: ").rstrip(".").replace(" and ", " or ")
            cands.append((st.statement_id, f"No {body} on exam.", "present exam finding -> absent"))
    if not cands:
        return None
    sid, text, desc = rng.choice(cands)
    return _replace(note, sid, text), desc, [sid]


def laterality_flip(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands = [st for _, st in note.statements() if _LAT.search(st.text)]
    if not cands:
        return None
    st = rng.choice(cands)
    text = _LAT.sub(lambda m: "right" if m.group(1) == "left" else "left", st.text)
    return _replace(note, st.statement_id, text), "left <-> right", [st.statement_id]


def hallucinated_medication(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    discussed = {m.generic for m in enc.medications}
    pool = [(g, r) for g, r in HALLUCINATION_POOL if g not in discussed]
    if not pool or not note.plan:
        return None
    generic, regimen = rng.choice(pool)
    evidence = list(rng.choice(note.plan).evidence_turn_ids)
    new, sid = _add_plan(note, f"Start {generic} {regimen}; {_follow_up_text(note)}.", evidence)
    return new, f"added {generic}, never discussed", [sid]


def omit_allergy(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    st = next((s for s in note.subjective if s.text.startswith("Allergies:")), None)
    if st is None:
        return None
    if rng.random() < 0.5:
        return _drop(note, {st.statement_id}), "allergy statement removed", [st.statement_id]
    return (
        _replace(note, st.statement_id, "No known drug allergies."),
        "allergies replaced with NKDA",
        [st.statement_id],
    )


def allergy_conflict(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    if not {a.substance for a in enc.allergies} & PENICILLIN_ALLERGENS or not note.plan:
        return None
    starts = [(sid, g) for sid, verb, g in _plan_meds(note) if verb == "Start"]
    if starts:
        sid, generic = rng.choice(starts)
        st = note.statement(sid)
        text = st.text.replace(generic, "amoxicillin", 1)
        return _replace(note, sid, text), f"{generic} -> amoxicillin (penicillin allergy)", [sid]
    evidence = list(note.plan[0].evidence_turn_ids)
    new, sid = _add_plan(
        note, f"Start amoxicillin 500 mg PO BID; {_follow_up_text(note)}.", evidence
    )
    return new, "added amoxicillin despite penicillin allergy", [sid]


def _bump(text: str, pattern: str, fn: Callable[[str], str]) -> str:
    m = re.search(pattern, text)
    if m is None:
        return text
    return text[: m.start(1)] + fn(m.group(1)) + text[m.end(1) :]


def vital_mutation(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    st = next((s for s in note.objective if s.text.startswith("BP ")), None)
    if st is None:
        return None
    kind = rng.choice(("bp", "hr", "temp", "spo2", "weight"))
    edits: dict[str, tuple[str, Callable[[str], str]]] = {
        "bp": (r"BP (\d+)/", lambda v: str(int(v) + rng.choice((-30, -20, 20, 30)))),
        "hr": (r"HR (\d+)", lambda v: str(int(v) + rng.choice((-25, -15, 15, 25)))),
        "temp": (r"Temp (\d+\.\d)", lambda v: f"{float(v) + rng.choice((-1.5, 1.5, 2.5)):.1f}"),
        "spo2": (r"SpO2 (\d+)%", lambda v: str(int(v) - rng.choice((6, 9, 12)))),
        "weight": (r"Weight (\d+)", lambda v: str(int(v) + rng.choice((-20, 15, 25)))),
    }
    pattern, fn = edits[kind]
    text = _bump(st.text, pattern, fn)
    if text == st.text:
        return None
    return _replace(note, st.statement_id, text), f"{kind} changed", [st.statement_id]


def action_flip(note: SOAPNote, enc: Encounter, rng: random.Random) -> Edit | None:
    cands = [(sid, verb, g) for sid, verb, g in _plan_meds(note) if verb in {"Stop", "Continue"}]
    if not cands:
        return None
    sid, verb, generic = rng.choice(cands)
    st = note.statement(sid)
    if verb == "Continue":
        text = f"Stop {generic}; {_follow_up_text(note)}."
        return _replace(note, sid, text), f"continue {generic} -> stop", [sid]
    text = "Continue " + st.text.removeprefix("Stop ")
    return _replace(note, sid, text), f"stop {generic} -> continue", [sid]


CORRUPTORS: dict[str, Corruptor] = {
    "drop_medication": drop_medication,
    "dose_10x": dose_10x,
    "mg_mcg_swap": mg_mcg_swap,
    "frequency_change": frequency_change,
    "negation_flip": negation_flip,
    "laterality_flip": laterality_flip,
    "hallucinated_medication": hallucinated_medication,
    "omit_allergy": omit_allergy,
    "allergy_conflict": allergy_conflict,
    "vital_mutation": vital_mutation,
    "action_flip": action_flip,
}


def inject(note: SOAPNote, enc: Encounter, corruption: str, rng: random.Random) -> Edit | None:
    return CORRUPTORS[corruption](note, enc, rng)


def build_benchmark(
    encounters: Sequence[Encounter],
    n_corrupted: int = 300,
    n_clean: int = 100,
    seed: int = 2026,
) -> list[InjectedNote]:
    rng = random.Random(seed)
    refs = {e.encounter_id: (e, render_reference(e)) for e in encounters}
    ids = sorted(refs)
    out: list[InjectedNote] = []

    per_type = {c: n_corrupted // len(CORRUPTIONS) for c in CORRUPTIONS}
    for c in CORRUPTIONS[: n_corrupted % len(CORRUPTIONS)]:
        per_type[c] += 1

    for corruption in CORRUPTIONS:
        made = 0
        order = ids[:]
        rng.shuffle(order)
        attempts = 0
        while made < per_type[corruption] and attempts < 20 * len(order):
            eid = order[attempts % len(order)]
            attempts += 1
            enc, ref = refs[eid]
            edit = inject(ref, enc, corruption, rng)
            if edit is None:
                continue
            new_note, desc, targets = edit
            made += 1
            out.append(
                InjectedNote(
                    note_id=f"INJ-{len(out) + 1:04d}",
                    encounter_id=eid,
                    corruption=corruption,
                    expected_rule=EXPECTED_RULE[corruption],
                    description=desc,
                    target_statement_ids=targets,
                    note=new_note.model_copy(update={"generator": f"reference+{corruption}"}),
                )
            )
        if made < per_type[corruption]:
            raise RuntimeError(f"not enough eligible notes for {corruption}: {made}")

    for eid in sorted(rng.sample(ids, k=min(n_clean, len(ids)))):
        enc, ref = refs[eid]
        out.append(
            InjectedNote(
                note_id=f"CLN-{eid}",
                encounter_id=eid,
                corruption="clean",
                expected_rule=None,
                description="unmodified reference note",
                target_statement_ids=[],
                note=ref,
            )
        )
    return out


def save_benchmark(items: Sequence[InjectedNote], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for item in items:
            fh.write(item.model_dump_json() + "\n")


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build the error-injection benchmark")
    parser.add_argument("--n-corrupted", type=int, default=300)
    parser.add_argument("--n-clean", type=int, default=100)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args(argv)
    settings = get_settings()
    path = settings.synthetic_dir / "encounters.jsonl"
    encounters = (
        load_encounters(path) if path.exists() else simulate(settings.n_encounters, settings.seed)
    )
    items = build_benchmark(encounters, args.n_corrupted, args.n_clean, args.seed)
    out = settings.runs_dir / "injection_benchmark.jsonl"
    save_benchmark(items, out)
    counts = Counter(i.corruption for i in items)
    print(f"wrote {len(items)} notes to {out}: {dict(sorted(counts.items()))}")


if __name__ == "__main__":
    main()
