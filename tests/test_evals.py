from __future__ import annotations

import random
from types import SimpleNamespace
from typing import Any

import pytest

from clinical_soap_summarizer.data import simulate
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.extract import default_extractor
from clinical_soap_summarizer.generate import render_reference
from evals import graders
from evals.error_injector import inject
from evals.report import render_report
from evals.run import evaluate_seed
from evals.self_review import LLMIssue, LLMReview, LLMSelfReviewer, SimulatedSelfReviewer


@pytest.fixture(scope="module")
def encounters() -> list[Encounter]:
    return simulate(25, seed=42)


def test_rouge_hand_computed() -> None:
    ref, hyp = "the cat sat on the mat", "the cat sat on a mat"
    assert graders.rouge_n(ref, hyp, 1).f1 == pytest.approx(5 / 6)
    assert graders.rouge_n(ref, hyp, 2).f1 == pytest.approx(3 / 5)
    assert graders.rouge_l(ref, hyp).f1 == pytest.approx(5 / 6)
    assert graders.rouge_l(ref, ref).f1 == 1.0
    assert graders.rouge_n("", hyp, 1).f1 == 0.0


def test_lcs_length() -> None:
    assert graders.lcs_length(list("ABCBDAB"), list("BDCABA")) == 4


def test_reference_notes_cover_ground_truth(encounters: list[Encounter]) -> None:
    ex = default_extractor()
    cov = graders.Coverage()
    for enc in encounters:
        note = render_reference(enc)
        nx = ex.extract_statements((s.statement_id, s.text) for _, s in note.statements())
        cov.merge(graders.fact_coverage(enc, note, nx, ex))
        assert graders.critical_errors(enc, note, nx) == [], enc.encounter_id
    assert sum(cov.covered.values()) / sum(cov.total.values()) > 0.99


def test_critical_errors_detects_injected_problems(encounters: list[Encounter]) -> None:
    ex = default_extractor()
    enc = next(
        e for e in encounters if any(m.unit == "mg" and m.action != "stop" for m in e.medications)
    )
    edit = inject(render_reference(enc), enc, "dose_10x", random.Random(1))
    assert edit is not None
    note = edit[0]
    nx = ex.extract_statements((s.statement_id, s.text) for _, s in note.statements())
    assert any(e.startswith("wrong strength") for e in graders.critical_errors(enc, note, nx))


def test_simulated_self_review_sees_numbers_but_not_negation(encounters: list[Encounter]) -> None:
    reviewer = SimulatedSelfReviewer()
    rng = random.Random(3)
    enc = encounters[0]
    clean = render_reference(enc)
    assert not reviewer.review(enc.transcript, clean).raised
    ten_x = inject(clean, enc, "dose_10x", rng)
    flipped = inject(clean, enc, "negation_flip", rng)
    assert ten_x is not None and flipped is not None
    assert reviewer.review(enc.transcript, ten_x[0]).raised
    assert not reviewer.review(enc.transcript, flipped[0]).raised  # documented blind spot


def test_llm_self_reviewer_with_mocked_client(encounters: list[Encounter]) -> None:
    calls: list[dict[str, Any]] = []

    class _Messages:
        def parse(self, **kw: Any) -> Any:
            calls.append(kw)
            review = LLMReview(
                issues=[LLMIssue(statement_id="P1", problem="wrong dose", severity="critical")],
                omissions=[],
            )
            return SimpleNamespace(parsed_output=review, stop_reason="end_turn")

    enc = encounters[0]
    result = LLMSelfReviewer(client=SimpleNamespace(messages=_Messages())).review(
        enc.transcript, render_reference(enc)
    )
    assert result.raised and result.flagged_statements == ["P1"]
    assert "NOTE\n[S1]" in calls[0]["messages"][0]["content"]


def test_evaluate_seed_structure_and_report() -> None:
    out = evaluate_seed(42, 40, ablation=False)
    gen, inj = out["generation"], out["injection"]
    assert gen["n_notes"] == 40
    assert 0 < gen["rouge"]["rouge1_f1"] <= 1
    assert inj["n_corrupted"] == 300 and inj["n_clean"] == 40  # clean set capped at n encounters
    assert set(inj["per_rule"]) >= {"MED-OMIT", "SECTION-COMPLETE"}
    metrics = {
        "ruleset_version": "x",
        "generator": "g",
        "self_review_baseline": "b",
        "aci_fixture": {"n_notes": 1, "rouge1_f1": 0.1, "rouge2_f1": 0.1, "rougeL_f1": 0.1},
        "dev": {**out, "seed": 42, "n_encounters": 40},
        "holdout": {**out, "seed": 7, "n_encounters": 40},
    }
    text = render_report(metrics)
    assert "All data is synthetic" in text and "| `MED-OMIT` |" in text
