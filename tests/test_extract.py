from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from clinical_soap_summarizer.data.schema import Transcript, Turn
from clinical_soap_summarizer.extract import ConText, extract_text, extract_transcript
from clinical_soap_summarizer.extract.clinical_ner import answer_polarity
from clinical_soap_summarizer.extract.context import tokenize
from clinical_soap_summarizer.extract.llm_extractor import (
    LLMExtractionResult,
    LLMExtractor,
    LLMFinding,
    LLMMedication,
)
from clinical_soap_summarizer.extract.sectionizer import sectionize, split_sentences
from clinical_soap_summarizer.llm import LLMRefusalError


def _transcript(*lines: tuple[str, str]) -> Transcript:
    return Transcript(
        encounter_id="T",
        turns=[Turn(turn_id=i, speaker=s, text=t) for i, (s, t) in enumerate(lines, start=1)],  # type: ignore[arg-type]
    )


def _finding(text: str, concept: str):  # type: ignore[no-untyped-def]
    found = [f for f in extract_text(text).findings if f.concept == concept]
    assert found, (text, concept, extract_text(text).findings)
    return found[0]


# ---------------------------------------------------------------- ConText
@pytest.mark.parametrize(
    ("text", "concept", "negated"),
    [
        ("Denies chest pain.", "chest pain", True),
        ("No fever, chills, or night sweats.", "chills", True),
        ("Denies fever but reports cough.", "cough", False),
        ("Denies fever but reports cough.", "fever", True),
        ("Patient reports headache.", "headache", False),
        ("Shortness of breath is absent.", "shortness of breath", True),
        ("No change in her chronic cough.", "cough", False),
        ("Negative for nausea and vomiting.", "vomiting", True),
    ],
)
def test_context_negation(text: str, concept: str, negated: bool) -> None:
    assert _finding(text, concept).negated is negated


def test_context_hypothetical_family_historical_uncertain() -> None:
    assert _finding(
        "If you get any chest pain, call us or go to the ER.", "chest pain"
    ).hypothetical
    assert _finding("My father had a heart attack.", "myocardial infarction").family
    assert _finding("History of rash as a child.", "rash").historical
    f = _finding("Family history of myocardial infarction in father.", "myocardial infarction")
    assert f.family and not f.asserted


def test_context_scope_window_is_bounded() -> None:
    ctx = ConText(max_forward=2)
    tokens = tokenize("no one mentioned anything at all about fever")
    hits = ctx.find_triggers(tokens)
    assert not ctx.modifiers(tokens, hits, 7, 8).negated


def test_questions_are_not_assertions() -> None:
    f = _finding("Any chest pain?", "chest pain")
    assert f.questioned and not f.asserted and not f.negated


# ---------------------------------------------------------------- site + laterality
@pytest.mark.parametrize(
    ("text", "concept", "lat", "negated"),
    [
        ("My left knee has been really aching.", "knee pain", "left", False),
        ("Pain in my right shoulder for a week.", "shoulder pain", "right", False),
        (
            "On exam, your left knee has some swelling and tenderness, but no redness.",
            "knee redness",
            "left",
            True,
        ),
        (
            "On exam, your left knee has some swelling and tenderness, but no redness.",
            "knee swelling",
            "left",
            False,
        ),
        ("Erythema of the right lower leg.", "leg redness", "right", False),
        ("No back tenderness.", "back tenderness", None, True),
    ],
)
def test_site_findings_and_laterality(
    text: str, concept: str, lat: str | None, negated: bool
) -> None:
    f = _finding(text, concept)
    assert f.laterality == lat
    assert f.negated is negated


# ---------------------------------------------------------------- medications
def test_dose_frequency_route_action() -> None:
    meds = extract_text("Continue lisinopril 10 mg PO daily.").medications
    assert len(meds) == 1
    m = meds[0]
    assert (m.generic, m.rxcui, m.strength, m.unit, m.frequency, m.route, m.action) == (
        "lisinopril",
        "29046",
        10.0,
        "mg",
        "QD",
        "PO",
        "continue",
    )


def test_brand_to_generic_and_number_words() -> None:
    m = extract_text("Lipitor twenty milligrams at bedtime.").medications[0]
    assert (m.generic, m.strength, m.unit, m.frequency) == ("atorvastatin", 20.0, "mg", "QHS")


def test_increase_from_to() -> None:
    m = extract_text("Let's increase your metformin from 500 to 1000 mg twice a day.").medications[
        0
    ]
    assert (m.action, m.previous_strength, m.strength, m.frequency) == (
        "increase",
        500.0,
        1000.0,
        "BID",
    )


def test_two_meds_in_one_sentence_get_their_own_actions() -> None:
    meds = extract_text("Start meloxicam 7.5 mg daily and stop the ibuprofen.").medications
    assert [(m.generic, m.action, m.strength) for m in meds] == [
        ("meloxicam", "start", 7.5),
        ("ibuprofen", "stop", None),
    ]


def test_mcg_and_units() -> None:
    m = extract_text("Levothyroxine 88 mcg every morning.").medications[0]
    assert (m.strength, m.unit, m.frequency) == (88.0, "mcg", "QD")
    m = extract_text("Lantus 20 units at bedtime.").medications[0]
    assert (m.generic, m.unit) == ("insulin glargine", "units")


def test_self_correction_keeps_the_corrected_dose() -> None:
    ex = extract_transcript(
        _transcript(
            ("doctor", "And the Singulair, what dose are you on?"),
            ("patient", "Um, 20 milligrams, no wait, 10 milligrams, at bedtime."),
        )
    )
    carried = next(m for m in ex.medications if m.carried)
    assert (carried.generic, carried.strength, carried.doses) == (
        "montelukast",
        10.0,
        ((10.0, "mg"),),
    )
    # without a correction cue both doses are kept and the first is primary
    m = extract_text("Metformin 500 mg and later 1000 mg.").medications[0]
    assert m.strength == 500.0 and len(m.doses) == 2


def test_prn() -> None:
    m = extract_text("Ibuprofen 400 mg as needed.").medications[0]
    assert m.prn and m.frequency is None


# ---------------------------------------------------------------- allergies
def test_allergies_vs_medications() -> None:
    ex = extract_text("Allergies: penicillin (hives); possible sulfa (rash).")
    assert {a.substance for a in ex.allergies} == {"penicillin", "sulfa"}
    assert not ex.medications
    assert not ex.findings  # rash is a reaction here, not a current finding
    assert [a.uncertain for a in ex.allergies] == [False, True]


def test_drug_allergy_maps_to_generic_and_nkda() -> None:
    assert extract_text("Allergic to Keflex.").allergies[0].substance == "cephalexin"
    assert extract_text("No known drug allergies.").nkda_sources == [0]


def test_started_drug_in_allergy_sentence_is_a_medication() -> None:
    ex = extract_text("Start azithromycin 500 mg daily given penicillin allergy.")
    assert [m.generic for m in ex.medications] == ["azithromycin"]
    assert [a.substance for a in ex.allergies] == ["penicillin"]


# ---------------------------------------------------------------- vitals / follow-up
def test_vitals_from_speech_and_note() -> None:
    spoken = extract_text(
        "Your blood pressure is 132 over 84, heart rate 76, temperature 98.6, "
        "oxygen saturation 97 percent, and your weight is 182 pounds."
    ).vitals
    note = extract_text("BP 132/84, HR 76, Temp 98.6 F, SpO2 97%, Weight 182 lb.").vitals
    key = lambda vs: sorted((v.kind, v.value, v.value2, v.unit) for v in vs)  # noqa: E731
    assert key(spoken) == key(note)
    assert len(note) == 5


def test_follow_up() -> None:
    fu = extract_text("Let's have you come back in four weeks.").follow_ups[0]
    assert (fu.amount, fu.period) == (4, "weeks")


# ---------------------------------------------------------------- dialogue context
def test_bare_no_negates_question_findings() -> None:
    ex = extract_transcript(_transcript(("doctor", "Any fevers or chills?"), ("patient", "Nope.")))
    patient = [f for f in ex.findings if f.source == 2]
    assert {(f.concept, f.negated) for f in patient} == {("fever", True), ("chills", True)}
    assert all(f.derived_from == 1 for f in patient)


def test_yes_answer_inherits_laterality() -> None:
    ex = extract_transcript(
        _transcript(("doctor", "Any swelling in your left leg?"), ("patient", "Yeah, a little."))
    )
    f = next(f for f in ex.findings if f.source == 2)
    assert (f.concept, f.negated, f.laterality) == ("leg swelling", False, "left")


def test_allergy_answer_context_and_nkda() -> None:
    ex = extract_transcript(
        _transcript(
            ("doctor", "Any allergies to medications?"),
            ("patient", "Penicillin, I get a rash."),
        )
    )
    assert [a.substance for a in ex.allergies] == ["penicillin"]
    assert not [f for f in ex.findings if f.concept == "rash"]
    ex = extract_transcript(
        _transcript(
            ("doctor", "Do you have any drug allergies?"), ("patient", "None that I know of.")
        )
    )
    assert ex.nkda_sources == [2]


def test_dose_carried_from_question() -> None:
    ex = extract_transcript(
        _transcript(
            ("doctor", "And the metformin, how are you taking that?"),
            ("patient", "Um, I think it's five hundred milligrams, twice a day."),
        )
    )
    carried = [m for m in ex.medications if m.carried]
    assert len(carried) == 1
    assert (carried[0].generic, carried[0].strength, carried[0].frequency) == (
        "metformin",
        500.0,
        "BID",
    )


@pytest.mark.parametrize(
    ("text", "polarity"),
    [
        ("Nope.", "no"),
        ("Um, no, none of that.", "no"),
        ("Uh, yeah, some.", "yes"),
        ("I think so.", None),
    ],
)
def test_answer_polarity(text: str, polarity: str | None) -> None:
    assert answer_polarity(text) == polarity


# ---------------------------------------------------------------- sectionizer
def test_split_sentences_keeps_decimals() -> None:
    sents = [s.text for s in split_sentences("Start meloxicam 7.5 mg daily. Follow up in 4 weeks.")]
    assert sents == ["Start meloxicam 7.5 mg daily.", "Follow up in 4 weeks."]


def test_sectionize_aci_style_note() -> None:
    note = "CHIEF COMPLAINT\n\nKnee pain.\n\nPHYSICAL EXAM\n\nBP 120/80.\n\nASSESSMENT AND PLAN\n\nStart meloxicam."
    sections = sectionize(note)
    assert [(s.header, s.soap) for s in sections] == [
        ("CHIEF COMPLAINT", "subjective"),
        ("PHYSICAL EXAM", "objective"),
        ("ASSESSMENT AND PLAN", "plan"),
    ]


# ---------------------------------------------------------------- LLM path (mocked)
class _FakeMessages:
    def __init__(self, result: Any, stop_reason: str = "end_turn") -> None:
        self.result = result
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(parsed_output=self.result, stop_reason=self.stop_reason)


def test_llm_extractor_normalises_through_lexicon() -> None:
    result = LLMExtractionResult(
        medications=[
            LLMMedication(name="Lipitor", strength=20, unit="mg", frequency="QHS", turn_ids=[3])
        ],
        allergies=[],
        no_known_allergies=True,
        findings=[LLMFinding(concept="trouble breathing", negated=True, turn_ids=[5])],
        vitals=[],
    )
    fake = _FakeMessages(result)
    client = SimpleNamespace(messages=fake)
    ex = LLMExtractor(client=client, model="claude-haiku-5-5").extract(
        _transcript(("doctor", "hello"))
    )
    assert fake.calls[0]["model"] == "claude-haiku-5-5"
    assert fake.calls[0]["output_format"] is LLMExtractionResult
    assert ex.medications[0].generic == "atorvastatin"
    assert ex.medications[0].source == 3
    assert ex.findings[0].concept == "shortness of breath"
    assert ex.nkda_sources


def test_llm_extractor_raises_on_refusal() -> None:
    client = SimpleNamespace(messages=_FakeMessages(None, stop_reason="refusal"))
    with pytest.raises(LLMRefusalError):
        LLMExtractor(client=client).extract(_transcript(("doctor", "hello")))
