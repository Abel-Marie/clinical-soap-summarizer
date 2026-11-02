"""UI-independent view model for the clinician review screen.

Everything the Streamlit app shows is computed here so it can be unit-tested without Streamlit:
which transcript turns to highlight for a selected statement, which statements carry flags,
and what the reviewer must provide before a decision can be recorded.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from clinical_soap_summarizer.audit import (
    MIN_OVERRIDE_CHARS,
    AuditEntry,
    AuditLog,
    ReviewDecision,
    record_decision,
)
from clinical_soap_summarizer.checklist import ChecklistEngine, ChecklistReport, Flag
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.generate.schema import Section, SOAPNote

SEVERITY_BADGE = {"critical": "CRITICAL", "major": "MAJOR", "minor": "minor"}
STATUS_HELP = {
    "PASS": "No critical or major flags. Review and sign as usual.",
    "NEEDS_REVIEW": "Major flags present. Acknowledge each flagged rule before signing.",
    "BLOCKED": (
        "Critical flags present. Edit or reject the note; signing it as-is requires a written "
        f"override reason (at least {MIN_OVERRIDE_CHARS} characters)."
    ),
}


@dataclass
class TurnView:
    turn_id: int
    speaker: str
    text: str
    highlighted: bool = False
    flagged: bool = False


@dataclass
class StatementView:
    statement_id: str
    section: Section
    text: str
    evidence_turn_ids: list[int]
    flags: list[Flag] = field(default_factory=list)

    @property
    def worst_severity(self) -> str | None:
        order = {"minor": 0, "major": 1, "critical": 2}
        return max((f.severity for f in self.flags), key=order.__getitem__, default=None)


@dataclass
class ReviewView:
    encounter_id: str
    status: str
    status_help: str
    turns: list[TurnView]
    statements: list[StatementView]
    note_level_flags: list[Flag]
    required_acknowledgements: list[str]
    override_required: bool


def build_view(
    transcript: Transcript,
    note: SOAPNote,
    report: ChecklistReport,
    selected_statement: str | None = None,
) -> ReviewView:
    by_statement: dict[str, list[Flag]] = {}
    note_level: list[Flag] = []
    flagged_turns: set[int] = set()
    for f in report.flags:
        flagged_turns.update(f.turn_ids)
        if f.statement_ids:
            for sid in f.statement_ids:
                by_statement.setdefault(sid, []).append(f)
        else:
            note_level.append(f)
    statements = [
        StatementView(
            st.statement_id,
            section,
            st.text,
            st.evidence_turn_ids,
            by_statement.get(st.statement_id, []),
        )
        for section, st in note.statements()
    ]
    highlight: set[int] = set()
    if selected_statement:
        highlight = set(note.statement(selected_statement).evidence_turn_ids)
        highlight.update(t for f in by_statement.get(selected_statement, []) for t in f.turn_ids)
    turns = [
        TurnView(t.turn_id, t.speaker, t.text, t.turn_id in highlight, t.turn_id in flagged_turns)
        for t in transcript.turns
    ]
    return ReviewView(
        encounter_id=note.encounter_id,
        status=report.status,
        status_help=STATUS_HELP[report.status],
        turns=turns,
        statements=statements,
        note_level_flags=note_level,
        required_acknowledgements=sorted(
            {f.rule_id for f in report.flags if f.severity == "major"}
        ),
        override_required=report.status == "BLOCKED",
    )


def apply_edit(note: SOAPNote, statement_id: str, new_text: str) -> SOAPNote:
    """Return a copy of the note with one statement's text replaced by the clinician's edit."""
    edited = note.model_copy(deep=True)
    for _, st in edited.statements():
        if st.statement_id == statement_id:
            st.text = new_text
    return edited.model_copy(update={"generator": f"{note.generator}+clinician-edit"})


def submit_decision(
    log: AuditLog,
    engine: ChecklistEngine,
    transcript: Transcript,
    final_note: SOAPNote,
    *,
    reviewer_id: str,
    decision: str,
    override_reason: str | None = None,
    acknowledged_rule_ids: list[str] | None = None,
    comment: str | None = None,
) -> tuple[AuditEntry, ChecklistReport]:
    """Re-run the checklist on the final (possibly edited) note, enforce the gate, and log."""
    report = engine.run(transcript, final_note)
    entry = record_decision(
        log,
        report,
        ReviewDecision(
            encounter_id=final_note.encounter_id,
            reviewer_id=reviewer_id,
            decision=decision,  # type: ignore[arg-type]
            final_note_hash=report.note_hash,
            override_reason=override_reason,
            acknowledged_rule_ids=acknowledged_rule_ids or [],
            comment=comment,
        ),
    )
    return entry, report
