# ADR 0003: Turn-level evidence provenance

- Status: accepted
- Date: 2026-11-02

## Context

A reviewer cannot verify a note statement without finding where in a 60-turn conversation it
came from. Character-span citations are brittle (paraphrase breaks them) and note-level citations
are useless. Speaker turns are the natural unit: diarised transcripts already have them, and
clinicians think in terms of "what the patient said when asked about X".

## Decision

- Every transcript turn has an integer `turn_id`, unique within the encounter.
- Every SOAP statement carries `evidence_turn_ids: list[int]` (non-empty for a valid note).
- The `EVIDENCE-LINK` rule (`major`) checks that:
  1. the list is non-empty,
  2. every ID exists in the transcript,
  3. at least one cited turn shares a clinical concept with the statement (same medication,
     allergen, finding, or vital type; for statements with no extractable entity, at least one
     shared content word).
- The review UI highlights the cited turns when a statement is selected.

## Consequences

- Wrong or missing citations are caught deterministically, independent of whether the statement
  itself is correct.
- Concept overlap is a weak test: a statement can cite a relevant turn and still misstate it.
  That is what the content rules (`DOSE-MISMATCH`, `NEGATION-FLIP`, ...) are for.
- The live generator must be prompted with numbered turns and asked to cite them; the response
  schema makes the field mandatory.
