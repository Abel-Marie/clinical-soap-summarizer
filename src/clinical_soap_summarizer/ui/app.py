"""Streamlit clinician review UI (optional extra: ``uv sync --extra ui``; ``make ui``).

Left: transcript turns, with the evidence turns of the selected statement highlighted.
Right: the SOAP note with per-statement flags, the gate status, and the decision form.
BLOCKED notes cannot be signed without a written override reason; every decision is appended to
the hash-chained audit log.

Synthetic data only. Not a medical device.
"""

from __future__ import annotations

import html

import streamlit as st

from clinical_soap_summarizer.audit import AuditLog, GateViolationError, verify_chain
from clinical_soap_summarizer.checklist import ChecklistEngine
from clinical_soap_summarizer.cli import load_or_simulate
from clinical_soap_summarizer.config import get_settings
from clinical_soap_summarizer.data import Encounter
from clinical_soap_summarizer.generate import TemplateSOAPGenerator, header_for
from clinical_soap_summarizer.ui.view_model import apply_edit, build_view, submit_decision

SEVERITY_COLOR = {"critical": "#b42318", "major": "#b54708", "minor": "#475467"}
STATUS_COLOR = {"PASS": "#067647", "NEEDS_REVIEW": "#b54708", "BLOCKED": "#b42318"}


@st.cache_resource
def _engine() -> ChecklistEngine:
    return ChecklistEngine()


@st.cache_data
def _encounters() -> list[Encounter]:
    return load_or_simulate(get_settings())


def main() -> None:
    settings = get_settings()
    st.set_page_config(page_title="SOAP note review", layout="wide")
    st.caption("Synthetic data only - engineering demonstration, not a medical device.")

    encounters = _encounters()
    ids = [e.encounter_id for e in encounters]
    eid = st.sidebar.selectbox("Encounter", ids)
    reviewer = st.sidebar.text_input("Reviewer ID", value="clinician-demo")
    enc = next(e for e in encounters if e.encounter_id == eid)

    note_key = f"note-{eid}"
    if note_key not in st.session_state:
        st.session_state[note_key] = TemplateSOAPGenerator(seed=settings.seed).generate(
            enc.transcript, header_for(enc)
        )
    note = st.session_state[note_key]
    engine = _engine()
    report = engine.run(enc.transcript, note)

    statement_ids = [s.statement_id for _, s in note.statements()]
    selected = st.sidebar.selectbox("Highlight evidence for", ["(none)", *statement_ids])
    view = build_view(enc.transcript, note, report, None if selected == "(none)" else selected)

    color = STATUS_COLOR[view.status]
    st.markdown(
        f"<h3 style='color:{color}'>{view.status}</h3><p>{html.escape(view.status_help)}</p>",
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)
    with left:
        st.subheader("Transcript")
        for t in view.turns:
            style = "background:#fff3c4;" if t.highlighted else ""
            mark = " &#9888;" if t.flagged else ""
            st.markdown(
                f"<div style='{style}padding:2px 6px'><b>[{t.turn_id}] {t.speaker.upper()}</b>{mark}: "
                f"{html.escape(t.text)}</div>",
                unsafe_allow_html=True,
            )
    with right:
        st.subheader("SOAP note")
        current_section = None
        for s in view.statements:
            if s.section != current_section:
                st.markdown(f"**{s.section.upper()}**")
                current_section = s.section
            badge = ""
            if s.worst_severity:
                badge = (
                    f" <span style='color:{SEVERITY_COLOR[s.worst_severity]}'>"
                    f"[{s.worst_severity.upper()}]</span>"
                )
            st.markdown(
                f"`{s.statement_id}` {html.escape(s.text)}{badge} "
                f"<small>(turns {', '.join(map(str, s.evidence_turn_ids))})</small>",
                unsafe_allow_html=True,
            )
            for f in s.flags:
                st.caption(f"{f.rule_id} ({f.severity}): {f.message}")
        for f in view.note_level_flags:
            st.warning(f"{f.rule_id} ({f.severity}): {f.message}")

        st.subheader("Edit a statement")
        edit_id = st.selectbox("Statement", statement_ids, key=f"edit-{eid}")
        new_text = st.text_area(
            "Text", value=note.statement(edit_id).text, key=f"text-{eid}-{edit_id}"
        )
        if st.button("Apply edit"):
            st.session_state[note_key] = apply_edit(note, edit_id, new_text)
            st.rerun()

        st.subheader("Decision")
        decision = st.radio("Decision", ["accept", "edit", "reject"], horizontal=True)
        acknowledged = st.multiselect(
            "Acknowledge flagged major rules", view.required_acknowledgements
        )
        reason = st.text_area(
            "Override reason (required to sign a BLOCKED note)",
            disabled=not view.override_required,
        )
        if st.button("Record decision"):
            log = AuditLog(settings.audit_log_path)
            try:
                entry, final = submit_decision(
                    log,
                    engine,
                    enc.transcript,
                    note,
                    reviewer_id=reviewer,
                    decision=decision,
                    override_reason=reason or None,
                    acknowledged_rule_ids=acknowledged,
                )
            except GateViolationError as exc:
                st.error(str(exc))
            else:
                st.success(f"Logged as audit entry #{entry.seq} ({final.status}).")

    chain = verify_chain(settings.audit_log_path)
    st.sidebar.markdown(
        f"Audit log: {chain.n_entries} entries, chain {'valid' if chain.ok else 'BROKEN'}"
    )


if __name__ == "__main__":
    main()
