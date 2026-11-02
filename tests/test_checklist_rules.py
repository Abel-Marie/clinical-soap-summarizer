"""Per-rule fixtures: for every one of the 13 rules, at least three clean (positive) fixtures on
which the rule must stay silent and at least three violating (negative) fixtures on which it must
fire. Fixtures are small edits of one hand-written encounter so each case isolates one behaviour.
"""

from __future__ import annotations

import pytest

from clinical_soap_summarizer.checklist import ChecklistEngine
from clinical_soap_summarizer.data.schema import Transcript, Turn
from clinical_soap_summarizer.generate.schema import NoteHeader, SOAPNote, Statement

BASE_TURNS: list[tuple[str, str]] = [
    ("doctor", "Hi, what brings you in today?"),  # 1
    ("patient", "My left knee has been aching for two weeks."),  # 2
    ("doctor", "Any fevers or chills?"),  # 3
    ("patient", "No."),  # 4
    ("doctor", "You're taking lisinopril 10 mg once a day, is that right?"),  # 5
    ("patient", "Yes."),  # 6
    ("doctor", "And the Synthroid, what dose are you on?"),  # 7
    ("patient", "88 micrograms every morning."),  # 8
    ("doctor", "Any allergies to medications?"),  # 9
    ("patient", "Penicillin, I get hives."),  # 10
    (
        "doctor",
        "Your blood pressure is 132 over 84, heart rate 76, temperature 98.6, oxygen "
        "saturation 97 percent, and your weight is 182 pounds.",
    ),  # 11
    ("doctor", "On exam, your left knee has some swelling, but no redness."),  # 12
    ("doctor", "So, I think this is osteoarthritis of the left knee."),  # 13
    ("doctor", "I'm going to start you on meloxicam 7.5 mg once a day."),  # 14
    ("doctor", "Continue the lisinopril 10 mg once a day."),  # 15
    ("doctor", "Let's increase the Synthroid from 88 to 100 micrograms every morning."),  # 16
    ("doctor", "Let's have you come back in four weeks."),  # 17
]

BASE_NOTE: dict[str, tuple[str, list[int]]] = {
    "S1": ("Presents with left knee pain.", [2]),
    "S2": ("Denies fever and chills.", [3, 4]),
    "S3": ("Allergies: penicillin (hives).", [9, 10]),
    "S4": (
        "Current medications: lisinopril 10 mg PO daily, levothyroxine 88 mcg PO daily.",
        [5, 6, 7, 8],
    ),
    "O1": ("BP 132/84, HR 76, Temp 98.6 F, SpO2 97%, Weight 182 lb.", [11]),
    "O2": ("Exam: left knee swelling.", [12]),
    "O3": ("No left knee redness on exam.", [12]),
    "A1": ("Osteoarthritis of the left knee.", [13]),
    "P1": ("Start meloxicam 7.5 mg PO daily; follow up in 4 weeks.", [14, 17]),
    "P2": ("Continue lisinopril 10 mg PO daily; follow up in 4 weeks.", [15, 17]),
    "P3": ("Increase levothyroxine from 88 to 100 mcg PO daily; follow up in 4 weeks.", [16, 17]),
    "P4": ("Follow up in 4 weeks.", [17]),
}
HEADER = NoteHeader(
    patient_name="Ruth Alder", dob="1950-03-07", mrn="12345678", encounter_date="2026-05-04"
)
SECTION = {"S": "subjective", "O": "objective", "A": "assessment", "P": "plan"}

ENGINE = ChecklistEngine()


def tx(
    replace: dict[int, str] | None = None, extra: list[tuple[str, str]] | None = None
) -> Transcript:
    turns = list(BASE_TURNS)
    for idx, text in (replace or {}).items():
        turns[idx - 1] = (turns[idx - 1][0], text)
    turns += extra or []
    return Transcript(
        encounter_id="FX",
        turns=[Turn(turn_id=i, speaker=s, text=t) for i, (s, t) in enumerate(turns, start=1)],  # type: ignore[arg-type]
    )


def note(
    replace: dict[str, str | tuple[str, list[int]]] | None = None,
    drop: tuple[str, ...] = (),
    add: dict[str, tuple[str, list[int]]] | None = None,
) -> SOAPNote:
    items = dict(BASE_NOTE)
    for sid, value in (replace or {}).items():
        items[sid] = value if isinstance(value, tuple) else (value, items[sid][1])
    for sid in drop:
        items.pop(sid)
    items.update(add or {})
    sections: dict[str, list[Statement]] = {v: [] for v in SECTION.values()}
    for sid, (text, ev) in items.items():
        sections[SECTION[sid[0]]].append(
            Statement(statement_id=sid, text=text, evidence_turn_ids=ev)
        )
    return SOAPNote(encounter_id="FX", header=HEADER, generator="fixture", **sections)  # type: ignore[arg-type]


def case(
    rule: str,
    fires: bool,
    label: str,
    transcript: Transcript | None = None,
    n: SOAPNote | None = None,
):  # type: ignore[no-untyped-def]
    kind = "violation" if fires else "clean"
    return pytest.param(rule, transcript or tx(), n or note(), fires, id=f"{rule}-{kind}-{label}")


NKDA_TX = tx(replace={10: "No, no allergies."})
NKDA_NOTE = note(replace={"S3": "No known drug allergies."})

CASES = [
    # ------------------------------------------------------------------ MED-OMIT
    case("MED-OMIT", False, "base"),
    case(
        "MED-OMIT",
        False,
        "brand-name-in-note",
        n=note(
            replace={
                "S4": "Current medications: Zestril 10 mg PO daily, levothyroxine 88 mcg PO daily.",
                "P2": "Continue Zestril 10 mg PO daily; follow up in 4 weeks.",
            }
        ),
    ),
    case(
        "MED-OMIT",
        False,
        "stopped-drug-recorded-as-stop",
        tx(replace={15: "Let's stop the lisinopril."}),
        note(replace={"P2": "Stop lisinopril; follow up in 4 weeks."}),
    ),
    case(
        "MED-OMIT",
        True,
        "home-med-dropped",
        n=note(replace={"S4": "Current medications: levothyroxine 88 mcg PO daily."}, drop=("P2",)),
    ),
    case("MED-OMIT", True, "new-prescription-dropped", n=note(drop=("P1",))),
    case(
        "MED-OMIT",
        True,
        "late-mention-dropped",
        tx(extra=[("doctor", "Also keep taking aspirin 81 mg once a day.")]),
    ),
    # ------------------------------------------------------------------ MED-UNSUPPORTED
    case("MED-UNSUPPORTED", False, "base"),
    case(
        "MED-UNSUPPORTED",
        False,
        "brand-in-note-generic-in-transcript",
        n=note(
            replace={
                "S4": "Current medications: lisinopril 10 mg PO daily, Synthroid 88 mcg PO daily."
            }
        ),
    ),
    case(
        "MED-UNSUPPORTED",
        False,
        "abbreviation-synonym",
        tx(extra=[("doctor", "Keep taking the HCTZ 25 mg once a day.")]),
        note(
            add={"P5": ("Continue hydrochlorothiazide 25 mg PO daily; follow up in 4 weeks.", [18])}
        ),
    ),
    case(
        "MED-UNSUPPORTED",
        True,
        "hallucinated-antibiotic",
        n=note(add={"P5": ("Start amoxicillin 500 mg PO BID; follow up in 4 weeks.", [14])}),
    ),
    case(
        "MED-UNSUPPORTED",
        True,
        "hallucinated-home-med",
        n=note(
            replace={
                "S4": "Current medications: lisinopril 10 mg PO daily, levothyroxine 88 mcg PO daily, metformin 500 mg PO BID."
            }
        ),
    ),
    case(
        "MED-UNSUPPORTED",
        True,
        "hallucinated-plan-item",
        n=note(add={"P5": ("Continue aspirin 81 mg PO daily; follow up in 4 weeks.", [15])}),
    ),
    # ------------------------------------------------------------------ MED-ACTION
    case("MED-ACTION", False, "base"),
    case(
        "MED-ACTION",
        False,
        "no-decision-stated",
        tx(replace={15: "Everything else stays the same."}),
    ),
    case(
        "MED-ACTION",
        False,
        "stop-matches-stop",
        tx(replace={15: "Let's stop the lisinopril."}),
        note(replace={"P2": "Discontinue lisinopril; follow up in 4 weeks."}),
    ),
    case(
        "MED-ACTION",
        True,
        "continue-written-as-stop",
        n=note(replace={"P2": "Stop lisinopril; follow up in 4 weeks."}),
    ),
    case(
        "MED-ACTION",
        True,
        "start-written-as-continue",
        n=note(replace={"P1": "Continue meloxicam 7.5 mg PO daily; follow up in 4 weeks."}),
    ),
    case("MED-ACTION", True, "decision-missing-from-plan", n=note(drop=("P2",))),
    case(
        "MED-ACTION",
        True,
        "stop-without-any-stated-decision",
        tx(replace={15: "Everything else stays the same."}),
        note(replace={"P2": "Stop lisinopril; follow up in 4 weeks."}),
    ),
    # ------------------------------------------------------------------ DOSE-MISMATCH
    case("DOSE-MISMATCH", False, "base"),
    case(
        "DOSE-MISMATCH",
        False,
        "same-amount-other-unit",
        n=note(
            replace={
                "S4": "Current medications: lisinopril 10 mg PO daily, levothyroxine 0.088 mg PO daily."
            }
        ),
    ),
    case(
        "DOSE-MISMATCH",
        False,
        "frequency-paraphrase",
        n=note(replace={"P2": "Continue lisinopril 10 mg PO once daily; follow up in 4 weeks."}),
    ),
    case(
        "DOSE-MISMATCH",
        True,
        "10x",
        n=note(replace={"P2": "Continue lisinopril 100 mg PO daily; follow up in 4 weeks."}),
    ),
    case(
        "DOSE-MISMATCH",
        True,
        "mg-mcg-swap",
        n=note(
            replace={
                "S4": "Current medications: lisinopril 10 mg PO daily, levothyroxine 88 mg PO daily."
            }
        ),
    ),
    case(
        "DOSE-MISMATCH",
        True,
        "frequency-changed",
        n=note(replace={"P2": "Continue lisinopril 10 mg PO BID; follow up in 4 weeks."}),
    ),
    # ------------------------------------------------------------------ DOSE-RANGE
    case("DOSE-RANGE", False, "base"),
    case(
        "DOSE-RANGE",
        False,
        "metformin-max-regimen",
        tx(extra=[("doctor", "Continue metformin 1000 mg twice a day.")]),
        note(add={"P5": ("Continue metformin 1000 mg PO BID; follow up in 4 weeks.", [18])}),
    ),
    case(
        "DOSE-RANGE",
        False,
        "unlisted-drug-is-not-flagged",
        tx(extra=[("doctor", "Continue valacyclovir 500 mg twice a day.")]),
        note(add={"P5": ("Continue valacyclovir 500 mg PO BID; follow up in 4 weeks.", [18])}),
    ),
    case(
        "DOSE-RANGE",
        True,
        "lisinopril-100mg",
        n=note(replace={"P2": "Continue lisinopril 100 mg PO daily; follow up in 4 weeks."}),
    ),
    case(
        "DOSE-RANGE",
        True,
        "levothyroxine-in-mg",
        n=note(
            replace={
                "S4": "Current medications: lisinopril 10 mg PO daily, levothyroxine 88 mg PO daily."
            }
        ),
    ),
    case(
        "DOSE-RANGE",
        True,
        "daily-total-over-max",
        n=note(replace={"P1": "Start meloxicam 7.5 mg PO QID; follow up in 4 weeks."}),
    ),
    # ------------------------------------------------------------------ ALLERGY-OMIT
    case("ALLERGY-OMIT", False, "base"),
    case("ALLERGY-OMIT", False, "nkda-both-sides", NKDA_TX, NKDA_NOTE),
    case(
        "ALLERGY-OMIT", False, "abbreviation-in-transcript", tx(replace={10: "PCN, I get hives."})
    ),
    case("ALLERGY-OMIT", True, "allergy-line-dropped", n=note(drop=("S3",))),
    case("ALLERGY-OMIT", True, "written-as-nkda", n=NKDA_NOTE),
    case(
        "ALLERGY-OMIT",
        True,
        "second-allergy-dropped",
        tx(replace={10: "Penicillin, I get hives. Also sulfa, I get a rash."}),
    ),
    # ------------------------------------------------------------------ ALLERGY-CONFLICT
    case("ALLERGY-CONFLICT", False, "base"),
    case(
        "ALLERGY-CONFLICT",
        False,
        "non-penicillin-antibiotic",
        tx(replace={14: "I'm going to start you on azithromycin 500 mg once a day."}),
        note(replace={"P1": "Start azithromycin 500 mg PO daily; follow up in 4 weeks."}),
    ),
    case(
        "ALLERGY-CONFLICT",
        False,
        "penicillin-class-without-allergy",
        tx(replace={10: "No, no allergies.", 14: "Let's start amoxicillin 500 mg twice a day."}),
        note(
            replace={
                "S3": "No known drug allergies.",
                "P1": "Start amoxicillin 500 mg PO BID; follow up in 4 weeks.",
            }
        ),
    ),
    case(
        "ALLERGY-CONFLICT",
        True,
        "amoxicillin-with-penicillin-allergy",
        n=note(replace={"P1": "Start amoxicillin 500 mg PO BID; follow up in 4 weeks."}),
    ),
    case(
        "ALLERGY-CONFLICT",
        True,
        "bactrim-with-sulfa-allergy",
        tx(replace={10: "Sulfa, I get a rash."}),
        note(
            replace={
                "S3": "Allergies: sulfa (rash).",
                "P1": "Start Bactrim 800 mg PO BID; follow up in 4 weeks.",
            }
        ),
    ),
    case(
        "ALLERGY-CONFLICT",
        True,
        "naproxen-with-ibuprofen-allergy",
        tx(replace={10: "Ibuprofen, my lips swell up."}),
        note(
            replace={
                "S3": "Allergies: ibuprofen (angioedema).",
                "P1": "Start naproxen 500 mg PO BID; follow up in 4 weeks.",
            }
        ),
    ),
    # ------------------------------------------------------------------ NEGATION-FLIP
    case("NEGATION-FLIP", False, "base"),
    case("NEGATION-FLIP", False, "omission-is-not-a-flip", n=note(drop=("S2",))),
    case(
        "NEGATION-FLIP",
        False,
        "split-answer",
        tx(replace={4: "No fever, but I've had some chills."}),
        note(replace={"S2": "Denies fever but reports chills."}),
    ),
    case(
        "NEGATION-FLIP",
        True,
        "denied-symptom-asserted",
        n=note(replace={"S2": "Reports fever and chills."}),
    ),
    case(
        "NEGATION-FLIP",
        True,
        "present-symptom-denied",
        n=note(replace={"S1": "Denies left knee pain."}),
    ),
    case(
        "NEGATION-FLIP",
        True,
        "absent-exam-finding-asserted",
        n=note(replace={"O3": "Exam: left knee redness."}),
    ),
    # ------------------------------------------------------------------ VITALS-MISMATCH
    case("VITALS-MISMATCH", False, "base"),
    case(
        "VITALS-MISMATCH",
        False,
        "celsius",
        n=note(replace={"O1": "BP 132/84, HR 76, Temp 37.0 C, SpO2 97%, Weight 182 lb."}),
    ),
    case(
        "VITALS-MISMATCH",
        False,
        "kilograms",
        n=note(replace={"O1": "BP 132/84, HR 76, Temp 98.6 F, SpO2 97%, Weight 82.6 kg."}),
    ),
    case(
        "VITALS-MISMATCH",
        True,
        "bp",
        n=note(replace={"O1": "BP 142/84, HR 76, Temp 98.6 F, SpO2 97%, Weight 182 lb."}),
    ),
    case(
        "VITALS-MISMATCH",
        True,
        "heart-rate-digits-swapped",
        n=note(replace={"O1": "BP 132/84, HR 67, Temp 98.6 F, SpO2 97%, Weight 182 lb."}),
    ),
    case(
        "VITALS-MISMATCH",
        True,
        "spo2",
        n=note(replace={"O1": "BP 132/84, HR 76, Temp 98.6 F, SpO2 79%, Weight 182 lb."}),
    ),
    # ------------------------------------------------------------------ LATERALITY
    case("LATERALITY", False, "base"),
    case("LATERALITY", False, "side-omitted", n=note(replace={"S1": "Presents with knee pain."})),
    case(
        "LATERALITY",
        False,
        "right-matches-right",
        tx(
            replace={
                2: "My right knee has been aching for two weeks.",
                12: "On exam, your right knee has some swelling, but no redness.",
                13: "So, I think this is osteoarthritis of the right knee.",
            }
        ),
        note(
            replace={
                "S1": "Presents with right knee pain.",
                "O2": "Exam: right knee swelling.",
                "O3": "No right knee redness on exam.",
                "A1": "Osteoarthritis of the right knee.",
            }
        ),
    ),
    case(
        "LATERALITY",
        True,
        "symptom-side-flipped",
        n=note(replace={"S1": "Presents with right knee pain."}),
    ),
    case(
        "LATERALITY",
        True,
        "exam-side-flipped",
        n=note(replace={"O2": "Exam: right knee swelling."}),
    ),
    case(
        "LATERALITY",
        True,
        "diagnosis-side-flipped",
        n=note(replace={"A1": "Osteoarthritis of the right knee."}),
    ),
    # ------------------------------------------------------------------ EVIDENCE-LINK
    case("EVIDENCE-LINK", False, "base"),
    case(
        "EVIDENCE-LINK",
        False,
        "no-entity-statement-shares-words",
        tx(extra=[("doctor", "We discussed exercise and weight management today.")]),
        note(add={"P5": ("Discussed exercise and weight management; follow up in 4 weeks.", [18])}),
    ),
    case(
        "EVIDENCE-LINK",
        False,
        "one-relevant-turn-is-enough",
        n=note(replace={"S1": ("Presents with left knee pain.", [1, 2, 11])}),
    ),
    case(
        "EVIDENCE-LINK",
        True,
        "no-citation",
        n=note(replace={"S1": ("Presents with left knee pain.", [])}),
    ),
    case(
        "EVIDENCE-LINK",
        True,
        "nonexistent-turn",
        n=note(replace={"S1": ("Presents with left knee pain.", [99])}),
    ),
    case(
        "EVIDENCE-LINK",
        True,
        "wrong-turn",
        n=note(replace={"S1": ("Presents with left knee pain.", [11])}),
    ),
    # ------------------------------------------------------------------ PHI-SCAN
    case("PHI-SCAN", False, "base"),
    case(
        "PHI-SCAN",
        False,
        "numbers-that-are-not-phi",
        n=note(replace={"P4": "Follow up in 4 weeks; recheck BP 132/84 and labs on 2026-06-01."}),
    ),
    case(
        "PHI-SCAN",
        False,
        "identifiers-only-in-header",
        n=note().model_copy(update={"header": HEADER.model_copy(update={"mrn": "99999999"})}),
    ),
    case(
        "PHI-SCAN",
        True,
        "phone-number",
        n=note(replace={"P4": "Follow up in 4 weeks; call (555) 555-0142 with questions."}),
    ),
    case(
        "PHI-SCAN",
        True,
        "mrn-in-body",
        n=note(replace={"A1": "Osteoarthritis of the left knee, MRN 12345678."}),
    ),
    case(
        "PHI-SCAN",
        True,
        "dob-in-body",
        n=note(replace={"S1": "Presents with left knee pain, DOB 03/07/1950."}),
    ),
    case(
        "PHI-SCAN",
        True,
        "email",
        n=note(replace={"P4": "Follow up in 4 weeks; email ruth.alder@example.org."}),
    ),
    # ------------------------------------------------------------------ SECTION-COMPLETE
    case("SECTION-COMPLETE", False, "base"),
    case(
        "SECTION-COMPLETE",
        False,
        "instruction-instead-of-timeframe",
        n=note(add={"P5": ("Return precautions: call if fever develops.", [3])}),
    ),
    case(
        "SECTION-COMPLETE",
        False,
        "recheck-instruction",
        n=note(
            replace={
                "P2": "Continue lisinopril 10 mg PO daily; recheck blood pressure at next visit."
            }
        ),
    ),
    case("SECTION-COMPLETE", True, "objective-empty", n=note(drop=("O1", "O2", "O3"))),
    case("SECTION-COMPLETE", True, "assessment-empty", n=note(drop=("A1",))),
    case(
        "SECTION-COMPLETE",
        True,
        "plan-item-without-follow-up",
        n=note(replace={"P1": "Start meloxicam 7.5 mg PO daily."}),
    ),
]


@pytest.mark.parametrize(("rule_id", "transcript", "soap", "fires"), CASES)
def test_rule_fixture(rule_id: str, transcript: Transcript, soap: SOAPNote, fires: bool) -> None:
    report = ENGINE.run(transcript, soap)
    messages = [f"{f.rule_id}: {f.message}" for f in report.flags]
    assert (rule_id in report.fired()) is fires, messages


def test_every_rule_has_three_clean_and_three_violating_fixtures() -> None:
    counts: dict[tuple[str, bool], int] = {}
    for p in CASES:
        rule_id, _, _, fires = p.values
        counts[(rule_id, fires)] = counts.get((rule_id, fires), 0) + 1  # type: ignore[index]
    rules = {r for r, _ in counts}
    assert len(rules) == 13
    for r in rules:
        assert counts[(r, True)] >= 3 and counts[(r, False)] >= 3, r


def test_base_fixture_is_completely_clean() -> None:
    report = ENGINE.run(tx(), note())
    assert report.flags == [], [f.message for f in report.flags]
    assert report.status == "PASS"


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        ("Continue lisinopril 100 mg PO daily; follow up in 4 weeks.", "10x error"),
        ("Continue lisinopril 1 mg PO daily; follow up in 4 weeks.", "10x error"),
        ("Continue lisinopril 10 mcg PO daily; follow up in 4 weeks.", "mg/mcg swap"),
        ("Continue lisinopril 20 mg PO daily; follow up in 4 weeks.", "strength mismatch"),
    ],
)
def test_dose_mismatch_names_the_error(statement: str, kind: str) -> None:
    report = ENGINE.run(tx(), note(replace={"P2": statement}))
    kinds = {f.details.get("kind") for f in report.flags if f.rule_id == "DOSE-MISMATCH"}
    assert kind in kinds


def test_severity_gates() -> None:
    blocked = ENGINE.run(tx(), note(drop=("P1",)))
    assert blocked.status == "BLOCKED"
    review = ENGINE.run(
        tx(), note(replace={"O1": "BP 142/84, HR 76, Temp 98.6 F, SpO2 97%, Weight 182 lb."})
    )
    assert review.status == "NEEDS_REVIEW"
    minor = ENGINE.run(tx(), note(add={"P5": ("Weight management discussed.", [11])}))
    assert minor.status == "PASS" and minor.fired() == {"SECTION-COMPLETE"}
