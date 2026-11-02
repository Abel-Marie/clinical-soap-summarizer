"""PASS / NEEDS_REVIEW / BLOCKED gate for clinician decisions, and a SHA-256 hash-chained,
append-only JSONL audit log (ADR 0004).

Every entry stores ``prev_hash`` (the previous entry's ``entry_hash``; 64 zeros for the first)
and ``entry_hash = sha256(canonical_json({seq, timestamp, event_type, payload, prev_hash}))``.
:func:`verify_chain` recomputes every hash and link and reports the first broken entry.

Tamper-evident, not tamper-proof: deleting the *tail* of the file leaves a valid shorter chain.
Anchor :attr:`ChainVerification.head_hash` somewhere write-once to detect that.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from clinical_soap_summarizer.checklist.engine import ChecklistReport

GENESIS_HASH = "0" * 64
MIN_OVERRIDE_CHARS = 20

Decision = Literal["accept", "edit", "reject"]


def utc_now() -> datetime:
    return datetime.now(UTC)


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def compute_entry_hash(
    seq: int, timestamp: str, event_type: str, payload: dict[str, Any], prev_hash: str
) -> str:
    body = {
        "seq": seq,
        "timestamp": timestamp,
        "event_type": event_type,
        "payload": payload,
        "prev_hash": prev_hash,
    }
    return hashlib.sha256(canonical_json(body)).hexdigest()


class AuditEntry(BaseModel):
    seq: int
    timestamp: str
    event_type: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str

    def expected_hash(self) -> str:
        return compute_entry_hash(
            self.seq, self.timestamp, self.event_type, self.payload, self.prev_hash
        )


class ChainVerification(BaseModel):
    ok: bool
    n_entries: int
    head_hash: str | None = None
    first_bad_seq: int | None = None
    reason: str | None = None


class AuditLog:
    """Append-only JSONL log. Only :meth:`append` writes, always in append mode."""

    def __init__(self, path: Path, clock: Callable[[], datetime] = utc_now) -> None:
        self.path = Path(path)
        self.clock = clock

    def _last(self) -> AuditEntry | None:
        if not self.path.exists():
            return None
        last_line = ""
        with self.path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    last_line = line
        return AuditEntry.model_validate_json(last_line) if last_line else None

    def append(self, event_type: str, payload: dict[str, Any]) -> AuditEntry:
        last = self._last()
        seq = 0 if last is None else last.seq + 1
        prev = GENESIS_HASH if last is None else last.entry_hash
        timestamp = self.clock().isoformat()
        payload = json.loads(canonical_json(payload))  # normalise to plain JSON types
        entry = AuditEntry(
            seq=seq,
            timestamp=timestamp,
            event_type=event_type,
            payload=payload,
            prev_hash=prev,
            entry_hash=compute_entry_hash(seq, timestamp, event_type, payload, prev),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(entry.model_dump_json() + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        return entry

    def entries(self) -> list[AuditEntry]:
        if not self.path.exists():
            return []
        with self.path.open(encoding="utf-8") as fh:
            return [AuditEntry.model_validate_json(line) for line in fh if line.strip()]

    def verify(self) -> ChainVerification:
        return verify_chain(self.path)


def verify_chain(path: Path) -> ChainVerification:
    path = Path(path)
    if not path.exists():
        return ChainVerification(ok=True, n_entries=0)
    prev = GENESIS_HASH
    n = 0
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh):
            if not line.strip():
                continue
            try:
                entry = AuditEntry.model_validate_json(line)
            except ValueError as exc:
                return ChainVerification(
                    ok=False, n_entries=n, first_bad_seq=lineno, reason=f"unparseable entry: {exc}"
                )
            if entry.seq != n:
                return ChainVerification(
                    ok=False,
                    n_entries=n,
                    first_bad_seq=entry.seq,
                    reason=f"sequence gap: expected {n}, found {entry.seq}",
                )
            if entry.prev_hash != prev:
                return ChainVerification(
                    ok=False, n_entries=n, first_bad_seq=entry.seq, reason="prev_hash does not link"
                )
            if entry.expected_hash() != entry.entry_hash:
                return ChainVerification(
                    ok=False, n_entries=n, first_bad_seq=entry.seq, reason="entry_hash mismatch"
                )
            prev = entry.entry_hash
            n += 1
    return ChainVerification(ok=True, n_entries=n, head_hash=prev if n else None)


# --------------------------------------------------------------------------- gate
class ReviewDecision(BaseModel):
    encounter_id: str
    reviewer_id: str
    decision: Decision
    final_note_hash: str
    override_reason: str | None = None
    acknowledged_rule_ids: list[str] = Field(default_factory=list)
    comment: str | None = None


class GateViolationError(ValueError):
    """The decision is not allowed for this gate status."""


def check_decision(report: ChecklistReport, decision: ReviewDecision) -> None:
    """Enforce the gate on a clinician decision about the *final* note's checklist report.

    * ``reject`` is always allowed.
    * ``BLOCKED``: accept/edit requires a written override reason (>= 20 characters).
    * ``NEEDS_REVIEW``: accept/edit requires acknowledging every flagged major rule.
    * ``PASS``: no extra requirement.
    """
    if decision.encounter_id != report.encounter_id:
        raise GateViolationError("decision and report are for different encounters")
    if decision.decision == "reject":
        return
    if decision.final_note_hash != report.note_hash:
        raise GateViolationError("final note hash does not match the checked note")
    if report.status == "BLOCKED":
        reason = (decision.override_reason or "").strip()
        if len(reason) < MIN_OVERRIDE_CHARS:
            raise GateViolationError(
                f"note is BLOCKED; signing requires an override reason of at least "
                f"{MIN_OVERRIDE_CHARS} characters"
            )
    elif report.status == "NEEDS_REVIEW":
        flagged = {f.rule_id for f in report.flags if f.severity == "major"}
        missing = flagged - set(decision.acknowledged_rule_ids)
        if missing:
            raise GateViolationError(f"acknowledge flagged rules before signing: {sorted(missing)}")


def record_decision(log: AuditLog, report: ChecklistReport, decision: ReviewDecision) -> AuditEntry:
    check_decision(report, decision)
    payload = {
        **decision.model_dump(),
        "gate_status": report.status,
        "ruleset_version": report.ruleset_version,
        "ruleset_sha256": report.ruleset_sha256,
        "override": report.status == "BLOCKED" and decision.decision != "reject",
    }
    return log.append("clinician_decision", payload)
