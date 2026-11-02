from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from clinical_soap_summarizer.config import REPO_ROOT
from clinical_soap_summarizer.data import (
    load_aci_bench,
    load_encounters,
    load_mts_dialog,
    save_encounters,
    simulate,
)
from clinical_soap_summarizer.data.catalog import DRUGS
from clinical_soap_summarizer.data.numbers import number_to_words, words_to_digits
from clinical_soap_summarizer.data.schema import Encounter

FIXTURES = REPO_ROOT / "data" / "fixtures"


@pytest.fixture(scope="module")
def encounters() -> list[Encounter]:
    return simulate(200, seed=42)


def test_simulator_is_deterministic() -> None:
    a = simulate(5, seed=7)
    b = simulate(5, seed=7)
    assert [e.model_dump() for e in a] == [e.model_dump() for e in b]
    c = simulate(5, seed=8)
    assert [e.model_dump() for e in a] != [e.model_dump() for e in c]


def test_simulator_produces_200_unique_encounters(encounters: list[Encounter]) -> None:
    assert len(encounters) == 200
    assert len({e.encounter_id for e in encounters}) == 200
    assert len({e.header.mrn for e in encounters}) > 190


def test_every_fact_is_grounded_in_at_least_one_turn(encounters: list[Encounter]) -> None:
    for enc in encounters:
        turn_facts = {f for t in enc.transcript.turns for f in t.fact_ids}
        missing = set(enc.all_fact_ids()) - turn_facts
        assert not missing, (enc.encounter_id, missing)
        # and no turn references a fact that does not exist
        assert turn_facts <= set(enc.all_fact_ids())


def test_turn_ids_are_sequential(encounters: list[Encounter]) -> None:
    for enc in encounters:
        assert [t.turn_id for t in enc.transcript.turns] == list(
            range(1, len(enc.transcript.turns) + 1)
        )


def test_medications_carry_rxnorm_codes_and_actions(encounters: list[Encounter]) -> None:
    actions: Counter[str] = Counter()
    for enc in encounters:
        for med in enc.medications:
            assert med.rxcui == DRUGS[med.generic].rxcui
            actions[med.action] += 1
            if med.action in {"increase", "decrease"}:
                assert med.previous_strength is not None
                assert med.previous_strength != med.strength
    assert {"continue", "start", "stop", "increase", "decrease"} <= set(actions)


def test_simulated_prescriptions_respect_allergies(encounters: list[Encounter]) -> None:
    for enc in encounters:
        allergens = {a.substance for a in enc.allergies}
        started = {m.generic for m in enc.medications if m.action == "start"}
        if "penicillin" in allergens or "amoxicillin" in allergens:
            assert not started & {"amoxicillin", "amoxicillin-clavulanate"}
        if "sulfa" in allergens:
            assert "sulfamethoxazole-trimethoprim" not in started


def test_hard_cases_are_present(encounters: list[Encounter]) -> None:
    seen = Counter(h for e in encounters for h in e.hard_cases)
    for case in (
        "bare_negative_answer",
        "patient_states_dose",
        "number_words",
        "dose_self_correction",
        "uncertain_allergy",
        "family_history",
        "hypothetical_precaution",
        "dob_in_transcript",
    ):
        assert seen[case] > 0, case


def test_negated_and_lateral_findings_exist(encounters: list[Encounter]) -> None:
    findings = [f for e in encounters for f in e.findings]
    assert sum(not f.present for f in findings) > 300
    assert {f.laterality for f in findings} >= {"left", "right", None}


def test_encounter_jsonl_roundtrip(tmp_path: Path, encounters: list[Encounter]) -> None:
    path = tmp_path / "enc.jsonl"
    assert save_encounters(encounters[:10], path) == 10
    assert load_encounters(path) == encounters[:10]


def test_aci_bench_loader() -> None:
    samples = load_aci_bench(FIXTURES / "aci_bench_sample.csv")
    assert len(samples) == 3
    first = samples[0].transcript
    assert first.source == "aci-bench"
    assert first.turns[0].speaker == "doctor"
    assert first.turns[1].speaker == "patient"
    assert "right knee" in first.turns[1].text
    assert "ASSESSMENT AND PLAN" in samples[0].reference_note


def test_mts_dialog_loader() -> None:
    samples = load_mts_dialog(FIXTURES / "mts_dialog_sample.csv")
    assert len(samples) == 4
    assert samples[1].section_header == "ALLERGY"
    assert [t.speaker for t in samples[0].transcript.turns][:2] == ["doctor", "patient"]
    assert samples[0].transcript.encounter_id == "MTS-0"


@pytest.mark.parametrize(
    ("value", "words"),
    [(500, "five hundred"), (7.5, "seven point five"), (0.4, "point four"), (88, "eighty-eight")],
)
def test_number_words_roundtrip(value: float, words: str) -> None:
    assert number_to_words(value) == words
    assert words_to_digits(f"take {words} milligrams") == f"take {value:g} milligrams"


def test_words_to_digits_leaves_other_words_alone() -> None:
    assert words_to_digits("tenderness once a day") == "tenderness once a day"
    assert words_to_digits("one hundred and twelve mcg") == "112 mcg"
