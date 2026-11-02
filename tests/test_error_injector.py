from __future__ import annotations

import random
from collections import Counter

import pytest

from clinical_soap_summarizer.checklist import ChecklistEngine
from clinical_soap_summarizer.data import simulate
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.generate import render_reference
from evals.error_injector import CORRUPTIONS, EXPECTED_RULE, build_benchmark, inject


@pytest.fixture(scope="module")
def encounters() -> list[Encounter]:
    return simulate(80, seed=42)


@pytest.fixture(scope="module")
def engine() -> ChecklistEngine:
    return ChecklistEngine()


def test_eleven_corruption_types_each_with_a_target_rule() -> None:
    assert len(CORRUPTIONS) == 11
    assert set(EXPECTED_RULE.values()) == {
        "MED-OMIT",
        "DOSE-MISMATCH",
        "NEGATION-FLIP",
        "LATERALITY",
        "MED-UNSUPPORTED",
        "ALLERGY-OMIT",
        "ALLERGY-CONFLICT",
        "VITALS-MISMATCH",
        "MED-ACTION",
    }


@pytest.mark.parametrize("corruption", CORRUPTIONS)
def test_each_corruption_edits_the_note_and_is_caught(
    corruption: str, encounters: list[Encounter], engine: ChecklistEngine
) -> None:
    rng = random.Random(0)
    applied = 0
    for enc in encounters:
        ref = render_reference(enc)
        edit = inject(ref, enc, corruption, rng)
        if edit is None:
            continue
        new, desc, targets = edit
        assert new.body_text() != ref.body_text(), desc
        assert targets
        if engine.run(enc.transcript, new).fired() >= {EXPECTED_RULE[corruption]}:
            applied += 1
        if applied >= 3:
            break
    assert applied >= 3, corruption


def test_benchmark_composition_and_determinism(encounters: list[Encounter]) -> None:
    a = build_benchmark(encounters, n_corrupted=33, n_clean=10, seed=1)
    b = build_benchmark(encounters, n_corrupted=33, n_clean=10, seed=1)
    assert [x.model_dump() for x in a] == [x.model_dump() for x in b]
    counts = Counter(x.corruption for x in a)
    assert counts["clean"] == 10
    assert all(counts[c] == 3 for c in CORRUPTIONS)
    assert len({x.note_id for x in a}) == len(a)
    clean = [x for x in a if x.corruption == "clean"]
    assert all(x.expected_rule is None for x in clean)


def test_default_benchmark_is_300_plus_100() -> None:
    items = build_benchmark(simulate(200, seed=42))
    counts = Counter(x.corruption for x in items)
    assert counts.pop("clean") == 100
    assert sum(counts.values()) == 300
    assert set(counts.values()) <= {27, 28}
