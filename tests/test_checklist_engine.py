from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from clinical_soap_summarizer.checklist import (
    REGISTRY,
    ChecklistEngine,
    Flag,
    RuleSetError,
    gate_status,
    load_ruleset,
)
from clinical_soap_summarizer.checklist.engine import RULES_YAML
from clinical_soap_summarizer.checklist.phi import scan
from clinical_soap_summarizer.data import simulate
from clinical_soap_summarizer.generate import NoteHeader, header_for, render_reference

SPEC_RULES = {
    "MED-OMIT": "critical",
    "MED-UNSUPPORTED": "critical",
    "MED-ACTION": "critical",
    "DOSE-MISMATCH": "critical",
    "DOSE-RANGE": "major",
    "ALLERGY-OMIT": "critical",
    "ALLERGY-CONFLICT": "critical",
    "NEGATION-FLIP": "critical",
    "VITALS-MISMATCH": "major",
    "LATERALITY": "major",
    "EVIDENCE-LINK": "major",
    "PHI-SCAN": "major",
    "SECTION-COMPLETE": "minor",
}


def test_ruleset_matches_spec_and_registry() -> None:
    rs = load_ruleset()
    assert {r.id: r.severity for r in rs.rules} == SPEC_RULES
    assert set(REGISTRY) == set(SPEC_RULES)
    assert rs.version == "1.0.0"
    assert len(rs.sha256) == 64


def _write_rules(tmp_path: Path, mutate) -> Path:  # type: ignore[no-untyped-def]
    raw = yaml.safe_load(RULES_YAML.read_text(encoding="utf-8"))
    mutate(raw)
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def test_ruleset_rejects_unknown_and_missing_rules(tmp_path: Path) -> None:
    with pytest.raises(RuleSetError):
        load_ruleset(_write_rules(tmp_path, lambda r: r["rules"].pop()))
    with pytest.raises(RuleSetError):
        load_ruleset(
            _write_rules(
                tmp_path,
                lambda r: r["rules"].append({"id": "NEW-RULE", "severity": "minor"}),
            )
        )


@pytest.mark.parametrize(
    ("severities", "status"),
    [
        ([], "PASS"),
        (["minor"], "PASS"),
        (["minor", "major"], "NEEDS_REVIEW"),
        (["major", "critical"], "BLOCKED"),
    ],
)
def test_gate_status(severities: list[str], status: str) -> None:
    flags = [Flag(rule_id="X", severity=s, message="m") for s in severities]  # type: ignore[arg-type]
    assert gate_status(flags) == status


def test_disabled_rule_does_not_run(tmp_path: Path) -> None:
    def disable(raw: dict) -> None:  # type: ignore[type-arg]
        for r in raw["rules"]:
            if r["id"] == "SECTION-COMPLETE":
                r["enabled"] = False

    engine = ChecklistEngine(ruleset=load_ruleset(_write_rules(tmp_path, disable)))
    enc = simulate(1, seed=3)[0]
    note = render_reference(enc).model_copy(update={"plan": []})
    report = engine.run(enc.transcript, note)
    assert "SECTION-COMPLETE" not in report.rules_run
    assert "SECTION-COMPLETE" not in report.fired()


def test_reference_note_report_fields() -> None:
    enc = simulate(1, seed=11)[0]
    note = render_reference(enc)
    report = ChecklistEngine().run(enc.transcript, note)
    assert report.encounter_id == enc.encounter_id
    assert report.note_hash == note.content_hash()
    assert report.rules_run == list(SPEC_RULES)
    assert report.counts().keys() == {"critical", "major", "minor"}


def test_phi_scanner_patterns_and_header_literals() -> None:
    header = NoteHeader(patient_name="Ruth Alder", dob="1950-03-07", mrn="12345678")
    kinds = lambda text: {h.kind for h in scan(text, header)}  # noqa: E731
    assert kinds("SSN 123-45-6789 on file.") == {"SSN"}
    assert kinds("Call (555) 555-0142 with results.") == {"PHONE"}
    assert kinds("Email ruth@example.org the plan.") == {"EMAIL"}
    assert kinds("MRN: 12345678.") == {"MRN"}
    assert kinds("DOB 3/7/1950.") == {"DOB"}
    assert kinds("Born March 7, 1950.") == {"DOB"}
    assert kinds("Patient Ruth Alder reports cough.") == {"NAME"}
    assert kinds("BP 132/84, HR 76, lisinopril 10 mg daily; follow up in 4 weeks.") == set()


def test_engine_caches_transcript_extraction() -> None:
    enc = simulate(1, seed=5)[0]
    engine = ChecklistEngine()
    note = render_reference(enc)
    engine.run(enc.transcript, note)
    engine.run(enc.transcript, note.model_copy(update={"header": header_for(enc)}))
    assert len(engine._tx_cache) == 1
