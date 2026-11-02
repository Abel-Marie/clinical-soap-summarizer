from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from clinical_soap_summarizer.audit import (
    GENESIS_HASH,
    AuditLog,
    GateViolationError,
    ReviewDecision,
    check_decision,
    record_decision,
    record_gate,
    verify_chain,
)
from clinical_soap_summarizer.checklist import ChecklistReport, Flag
from clinical_soap_summarizer.cli import main as cli_main


class _Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 2, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.t += timedelta(seconds=1)
        return self.t


def _report(status: str, flags: list[Flag] | None = None) -> ChecklistReport:
    return ChecklistReport(
        encounter_id="E0001",
        note_hash="a" * 64,
        generator="template-v1",
        ruleset_version="1.0.0",
        ruleset_sha256="b" * 64,
        rules_run=["MED-OMIT"],
        flags=flags or [],
        status=status,  # type: ignore[arg-type]
    )


def _decision(**kw: object) -> ReviewDecision:
    base: dict[str, object] = {
        "encounter_id": "E0001",
        "reviewer_id": "clinician-7",
        "decision": "accept",
        "final_note_hash": "a" * 64,
    }
    base.update(kw)
    return ReviewDecision(**base)  # type: ignore[arg-type]


@pytest.fixture
def log(tmp_path: Path) -> AuditLog:
    log = AuditLog(tmp_path / "audit.jsonl", clock=_Clock())
    for i in range(5):
        log.append("event", {"i": i, "note": f"n{i}"})
    return log


def _lines(log: AuditLog) -> list[str]:
    return log.path.read_text(encoding="utf-8").splitlines()


def _write(log: AuditLog, lines: list[str]) -> None:
    log.path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ chain
def test_chain_links_and_verifies(log: AuditLog) -> None:
    entries = log.entries()
    assert [e.seq for e in entries] == [0, 1, 2, 3, 4]
    assert entries[0].prev_hash == GENESIS_HASH
    assert all(b.prev_hash == a.entry_hash for a, b in itertools.pairwise(entries))
    result = verify_chain(log.path)
    assert result.ok and result.n_entries == 5 and result.head_hash == entries[-1].entry_hash


def test_empty_or_missing_log_is_valid(tmp_path: Path) -> None:
    assert verify_chain(tmp_path / "none.jsonl").ok


def test_tampered_payload_is_detected(log: AuditLog) -> None:
    lines = _lines(log)
    entry = json.loads(lines[2])
    entry["payload"]["note"] = "edited"
    lines[2] = json.dumps(entry)
    _write(log, lines)
    result = verify_chain(log.path)
    assert not result.ok and result.first_bad_seq == 2 and result.reason == "entry_hash mismatch"


def test_rehashed_entry_breaks_the_next_link(log: AuditLog) -> None:
    from clinical_soap_summarizer.audit.logger import compute_entry_hash

    lines = _lines(log)
    entry = json.loads(lines[1])
    entry["payload"]["note"] = "edited"
    entry["entry_hash"] = compute_entry_hash(
        entry["seq"], entry["timestamp"], entry["event_type"], entry["payload"], entry["prev_hash"]
    )
    lines[1] = json.dumps(entry)
    _write(log, lines)
    result = verify_chain(log.path)
    assert (
        not result.ok and result.first_bad_seq == 2 and result.reason == "prev_hash does not link"
    )


def test_deleted_entry_is_detected(log: AuditLog) -> None:
    lines = _lines(log)
    del lines[1]
    _write(log, lines)
    result = verify_chain(log.path)
    assert not result.ok and "sequence gap" in (result.reason or "")


def test_reordered_entries_are_detected(log: AuditLog) -> None:
    lines = _lines(log)
    lines[1], lines[2] = lines[2], lines[1]
    _write(log, lines)
    assert not verify_chain(log.path).ok


def test_garbage_line_is_detected(log: AuditLog) -> None:
    _write(log, [*_lines(log), "{not json"])
    assert not verify_chain(log.path).ok


def test_tail_truncation_needs_an_external_anchor(log: AuditLog) -> None:
    anchored_head = verify_chain(log.path).head_hash
    _write(log, _lines(log)[:-1])
    result = verify_chain(log.path)
    assert result.ok  # the file alone cannot tell
    assert result.head_hash != anchored_head  # but the anchored head hash can


def test_append_continues_the_chain_across_instances(log: AuditLog) -> None:
    again = AuditLog(log.path)
    entry = again.append("event", {"i": 5})
    assert entry.seq == 5
    assert verify_chain(log.path).ok


# ------------------------------------------------------------------ gate
def test_blocked_requires_override_reason() -> None:
    blocked = _report("BLOCKED", [Flag(rule_id="MED-OMIT", severity="critical", message="m")])
    with pytest.raises(GateViolationError):
        check_decision(blocked, _decision())
    with pytest.raises(GateViolationError):
        check_decision(blocked, _decision(override_reason="ok"))
    check_decision(blocked, _decision(override_reason="Patient confirmed by phone it was stopped."))
    check_decision(blocked, _decision(decision="reject"))


def test_needs_review_requires_acknowledging_major_flags() -> None:
    report = _report(
        "NEEDS_REVIEW", [Flag(rule_id="VITALS-MISMATCH", severity="major", message="m")]
    )
    with pytest.raises(GateViolationError):
        check_decision(report, _decision())
    check_decision(report, _decision(acknowledged_rule_ids=["VITALS-MISMATCH"]))


def test_pass_and_hash_mismatch() -> None:
    check_decision(_report("PASS"), _decision())
    with pytest.raises(GateViolationError):
        check_decision(_report("PASS"), _decision(final_note_hash="c" * 64))
    with pytest.raises(GateViolationError):
        check_decision(_report("PASS"), _decision(encounter_id="E9999"))


def test_record_gate_and_decision(tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "a.jsonl", clock=_Clock())
    blocked = _report("BLOCKED", [Flag(rule_id="MED-OMIT", severity="critical", message="m")])
    record_gate(log, blocked)
    with pytest.raises(GateViolationError):
        record_decision(log, blocked, _decision())
    assert len(log.entries()) == 1  # a refused decision is not logged
    entry = record_decision(
        log, blocked, _decision(override_reason="Discussed with pharmacist; omission intentional.")
    )
    assert entry.payload["override"] is True
    assert entry.payload["gate_status"] == "BLOCKED"
    assert [e.event_type for e in log.entries()] == ["checklist_gate", "clinician_decision"]
    assert set(log.entries()[0].payload) >= {"note_hash", "ruleset_sha256", "flags"}
    assert "text" not in log.entries()[0].payload  # hashes only, no note text
    assert verify_chain(log.path).ok


def test_cli_run_writes_a_valid_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CSS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CSS_N_ENCOUNTERS", "6")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    cli_main(["data"])
    cli_main(["run"])
    log_path = tmp_path / "runs" / "audit_log.jsonl"
    result = verify_chain(log_path)
    assert result.ok and result.n_entries == 6
    assert len((tmp_path / "runs" / "reports.jsonl").read_text().splitlines()) == 6
    cli_main(["verify-audit"])
