# Standard operating procedure: clinician review of generated notes

Scope: how a reviewing clinician handles a generated SOAP note in the review UI
(`src/clinical_soap_summarizer/ui/app.py`). Written for a hypothetical deployment; this
repository uses synthetic data only.

## Principles

1. The generated note is a draft. The clinician who signs it is responsible for its content.
2. `PASS` means none of 13 specific checks fired. It does not mean the note is correct.
3. Every decision is recorded in the hash-chained audit log with the reviewer ID, the gate
   status, the rule-set version, and the hash of the final note.

## Procedure

1. **Open the encounter.** Confirm the header (patient, date) matches the visit.
2. **Read the status banner.**
   - `BLOCKED`: at least one critical flag. Go to step 4 before anything else.
   - `NEEDS_REVIEW`: major flags. Each flagged rule must be acknowledged.
   - `PASS`: no critical or major flags.
3. **Read the whole note against the transcript.** Select statements to highlight their evidence
   turns. Pay particular attention to what the checklist cannot see:
   - medications or allergies mentioned with unusual names or brands,
   - symptoms the patient denied that are missing from the note (no rule checks this),
   - anything said after a correction ("no wait", "I mean").
4. **Resolve flags.** For each flag, open the cited statement and turns, then either edit the
   statement (the checklist re-runs on the edited note) or decide the flag is wrong.
5. **Decide.**
   - **Reject** — always allowed; the note is not filed.
   - **Edit** — the gate is applied to the *edited* note.
   - **Accept** — `NEEDS_REVIEW` requires acknowledging each flagged major rule; `BLOCKED`
     requires a written override reason of at least 20 characters stating why the flagged
     content is clinically correct (e.g. "Patient confirmed by phone that lisinopril was stopped
     last month; transcript discussion was about the old dose.").
6. **Record.** The UI writes the decision to the audit log. If the log's chain verification shows
   `BROKEN`, stop and escalate to the safety officer.

## Overrides

- Overrides are expected to be rare. The safety officer reviews every override weekly
  (`event_type = clinician_decision`, `override = true`) and reports rule-level override rates.
- A rule whose flags are routinely overridden is a candidate for a change request
  (`change-control.md`) — either the rule is wrong or the generator has a systematic problem.

## Escalation

| Situation | Action |
|---|---|
| Audit chain verification fails | Stop signing; escalate to safety officer and engineering |
| A harmful error passed the gate | File an incident with the encounter ID and note hash; add a regression fixture |
| Repeated false positives on one rule | Change request with examples |
