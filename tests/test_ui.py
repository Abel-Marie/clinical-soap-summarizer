from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from clinical_soap_summarizer.audit import AuditLog, GateViolationError, verify_chain
from clinical_soap_summarizer.checklist import ChecklistEngine
from clinical_soap_summarizer.data import simulate
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.generate import render_reference
from clinical_soap_summarizer.ui.view_model import apply_edit, build_view, submit_decision


@pytest.fixture(scope="module")
def enc() -> Encounter:
    engine = ChecklistEngine()
    return next(
        e
        for e in simulate(30, seed=42)
        if e.medications
        and e.allergies
        and engine.run(e.transcript, render_reference(e)).status == "PASS"
    )


@pytest.fixture(scope="module")
def engine() -> ChecklistEngine:
    return ChecklistEngine()


def _drop_first_plan_med(enc: Encounter):  # type: ignore[no-untyped-def]
    note = render_reference(enc)
    return note.model_copy(update={"plan": note.plan[1:]})


def test_view_highlights_evidence_and_flags(enc: Encounter, engine: ChecklistEngine) -> None:
    note = render_reference(enc)
    report = engine.run(enc.transcript, note)
    sid = note.subjective[0].statement_id
    view = build_view(enc.transcript, note, report, selected_statement=sid)
    highlighted = {t.turn_id for t in view.turns if t.highlighted}
    assert highlighted == set(note.subjective[0].evidence_turn_ids)
    assert [s.statement_id for s in view.statements] == [
        s.statement_id for _, s in note.statements()
    ]


def test_blocked_view_requires_override(enc: Encounter, engine: ChecklistEngine) -> None:
    note = _drop_first_plan_med(enc)
    report = engine.run(enc.transcript, note)
    view = build_view(enc.transcript, note, report)
    assert view.status == "BLOCKED" and view.override_required
    assert "override reason" in view.status_help


def test_submit_decision_enforces_gate_and_logs(
    tmp_path: Path, enc: Encounter, engine: ChecklistEngine
) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    blocked = _drop_first_plan_med(enc)
    with pytest.raises(GateViolationError):
        submit_decision(log, engine, enc.transcript, blocked, reviewer_id="c1", decision="accept")
    entry, report = submit_decision(
        log, engine, enc.transcript, blocked, reviewer_id="c1", decision="reject"
    )
    assert report.status == "BLOCKED" and entry.payload["decision"] == "reject"
    entry, report = submit_decision(
        log,
        engine,
        enc.transcript,
        render_reference(enc),
        reviewer_id="c1",
        decision="accept",
        acknowledged_rule_ids=[],
    )
    assert entry.payload["gate_status"] == report.status
    assert verify_chain(log.path).ok and verify_chain(log.path).n_entries == 2


def test_apply_edit_changes_only_one_statement(enc: Encounter) -> None:
    note = render_reference(enc)
    sid = note.plan[0].statement_id
    edited = apply_edit(note, sid, "Reject plan item; follow up in 1 week.")
    assert edited.statement(sid).text.startswith("Reject plan item")
    assert edited.content_hash() != note.content_hash()
    assert note.statement(sid).text != edited.statement(sid).text
    assert edited.generator.endswith("+clinician-edit")


def test_streamlit_app_imports_cleanly_when_installed() -> None:
    pytest.importorskip("streamlit")
    app = importlib.import_module("clinical_soap_summarizer.ui.app")
    assert callable(app.main)
