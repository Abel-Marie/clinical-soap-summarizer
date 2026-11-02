"""Audit report builder: turns a checklist report into the payload logged for a gate decision.

The payload records hashes and rule metadata, not note text, so PHI is not copied into the log.
"""

from __future__ import annotations

from typing import Any

from clinical_soap_summarizer.audit.logger import AuditEntry, AuditLog
from clinical_soap_summarizer.checklist.engine import ChecklistReport


def gate_payload(report: ChecklistReport) -> dict[str, Any]:
    return {
        "encounter_id": report.encounter_id,
        "note_hash": report.note_hash,
        "generator": report.generator,
        "status": report.status,
        "ruleset_version": report.ruleset_version,
        "ruleset_sha256": report.ruleset_sha256,
        "counts": report.counts(),
        "flags": [
            {
                "rule_id": f.rule_id,
                "severity": f.severity,
                "statement_ids": f.statement_ids,
                "turn_ids": f.turn_ids,
                "message": f.message,
            }
            for f in report.flags
        ],
    }


def record_gate(log: AuditLog, report: ChecklistReport) -> AuditEntry:
    return log.append("checklist_gate", gate_payload(report))


def summarize(report: ChecklistReport) -> str:
    c = report.counts()
    return (
        f"{report.encounter_id}: {report.status} "
        f"(critical={c['critical']}, major={c['major']}, minor={c['minor']})"
    )
