"""Gate enforcement for clinician decisions and the hash-chained append-only audit log."""

from clinical_soap_summarizer.audit.logger import (
    GENESIS_HASH,
    MIN_OVERRIDE_CHARS,
    AuditEntry,
    AuditLog,
    ChainVerification,
    GateViolationError,
    ReviewDecision,
    check_decision,
    record_decision,
    verify_chain,
)
from clinical_soap_summarizer.audit.report import gate_payload, record_gate, summarize

__all__ = [
    "GENESIS_HASH",
    "MIN_OVERRIDE_CHARS",
    "AuditEntry",
    "AuditLog",
    "ChainVerification",
    "GateViolationError",
    "ReviewDecision",
    "check_decision",
    "gate_payload",
    "record_decision",
    "record_gate",
    "summarize",
    "verify_chain",
]
