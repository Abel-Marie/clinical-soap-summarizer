# ADR 0004: Severity-driven gating and a tamper-evident audit log

- Status: accepted
- Date: 2026-11-02

## Context

Not every flag deserves the same friction. A missing follow-up timeframe should not stop a note;
a dropped anticoagulant must. Decisions on blocked notes also need to be attributable and
reviewable after the fact, and an audit trail that can be silently edited is not an audit trail.

## Decision

Gate:

| Highest severity among flags | Gate status | What the clinician must do |
|---|---|---|
| any `critical` | `BLOCKED` | Reject or edit; signing as-is requires a written override reason (min. 20 characters) |
| any `major` (no critical) | `NEEDS_REVIEW` | Acknowledge flags before signing |
| `minor` only, or none | `PASS` | Normal review |

Audit log (`audit/logger.py`):

- Append-only JSONL. Each entry holds `seq`, `timestamp` (UTC), `event_type`, `payload`,
  `prev_hash`, and `entry_hash`.
- `entry_hash = SHA-256(canonical JSON of {seq, timestamp, event_type, payload, prev_hash})`,
  with sorted keys and no insignificant whitespace. The first entry's `prev_hash` is 64 zeros.
- `verify_chain()` recomputes every hash and checks sequence numbers and links; it reports the
  first broken entry.
- Gate results record the note hash, rule-set version, `rules.yaml` hash, and every flag.
- Clinician decisions record the reviewer ID, decision (`accept`, `edit`, `reject`), override
  reason, and the hash of the final note text.

## Consequences

- Editing, deleting, inserting or reordering any entry is detected by `verify_chain()`.
- Truncating the *tail* of the log is not detectable from the file alone; deployments must
  anchor the head hash somewhere else (e.g. a write-once store). Documented in the risk register.
- The log is tamper-evident, not tamper-proof, and holds note hashes rather than note text so
  that PHI is not duplicated into it.
