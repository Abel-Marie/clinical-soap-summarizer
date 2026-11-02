# ADR 0001: Generation is probabilistic; the safety gate is deterministic

- Status: accepted
- Date: 2026-11-02

## Context

The note generator is an LLM in production (or a template generator offline). Its errors are
exactly the ones that matter clinically: omitted medications, wrong doses, flipped negations.
Two options for catching them:

1. Ask a model to review the note ("self-review" or a second "judge" model).
2. Write explicit, deterministic rules that compare note against transcript.

A model-based reviewer shares the generator's failure modes, gives different answers on
re-runs, cannot be unit-tested in the usual sense, and cannot be signed off by a clinical safety
officer rule by rule.

## Decision

- The safety gate is plain Python in `checklist/rules.py`. No model calls, no randomness.
- Each rule has an ID, a severity (`critical`, `major`, `minor`) and an `enabled` flag in
  `checklist/rules.yaml`, which also carries a semantic version for the rule set.
- The engine refuses to start if `rules.yaml` and the Python registry disagree (unknown or
  missing rule IDs).
- Every rule has at least three positive (clean) and three negative (violating) unit-test
  fixtures.
- The rule-set version and the SHA-256 of `rules.yaml` are written into every audit entry.
- Model-based review may be added as an *additional* signal, never as a replacement.

## Consequences

- The same note + transcript always produce the same flags; regressions are caught by tests.
- Rules only catch what they were written for. Coverage gaps are measured with the
  error-injection benchmark and against simulator ground truth, and are reported, not hidden.
- Rule changes go through change control (`docs/change-control.md`) with a version bump.
