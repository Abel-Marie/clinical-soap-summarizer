# Changelog

All dates are real commit dates. All metrics are on synthetic data and come from
`evals/results/` (see `docs/findings.md`).

## [1.0.0] — 2026-11-02

### Added
- Hash-chained, append-only JSONL audit log (`audit/logger.py`) with `verify_chain()`; gate
  enforcement for clinician decisions (BLOCKED requires a written override of at least 20
  characters; NEEDS_REVIEW requires acknowledging flagged major rules); `run` and
  `verify-audit` CLI stages.
- Streamlit clinician review UI (`ui/app.py`, optional `ui` extra) with evidence-turn
  highlighting, per-statement flags, statement editing and decision logging; UI-independent
  view model with tests.
- Evaluation harness (`evals/run.py`): ROUGE-1/2/L, entity recall, ground-truth fact coverage,
  ground-truth audit of gate decisions, per-rule recall / false-positive rate on the 400-note
  injection benchmark, simulated self-review baseline, dialogue-context ablation, held-out seed,
  `--check` reproducibility mode for CI, optional `--live` API runs.
- Governance documents: model card, NIST AI RMF risk register, checklist specification, human
  oversight SOP, data provenance, change control.

### Changed
- Rule set 1.0.0 → 1.1.0: `MED-ACTION` treats a discussed drug with no stated decision as an
  implied `continue`.
- Extractor: doses before a spoken self-correction ("no wait", "I mean", ...) are superseded.
- Drug lexicon 1.0.0 → 1.1.0: brand `Desyrel` → trazodone.
- Template generator infers SC / inhaled routes for insulin glargine and fluticasone.

### Results (rule set 1.1.0, dev seed 42 / held-out seed 7)
- Injected errors caught by the targeted rule: 300/300 / 300/300; clean reference notes
  passing: 100/100 / 100/100 (rule set 1.0.0: 298/300 and 96/100 dev; 291/300 and 97/100
  held-out).
- Generated notes with a ground-truth critical error that were BLOCKED: 11/11 / 10/11 (rule set
  1.0.0: 11/33 / 10/31).
- Fact coverage 96.9% / 97.0%; ROUGE-L F1 0.884 / 0.883 against the gold reference note.
- Simulated (non-LLM) self-review baseline flags 114/300 / 119/300 corrupted notes.

### Known issues
- Brand names missing from the lexicon (held-out: "Vibramycin") cause omissions that neither
  the generator nor the checklist can see.
- No rule checks omitted findings.

## [0.1.0] — 2026-11-02

### Added
- Project scaffold (uv, ruff, mypy, pytest, pre-commit with gitleaks, CI), design document and
  four ADRs.
- Seeded Synthea-style encounter and transcript simulator (200 encounters, ground-truth fact
  IDs on every turn) and ACI-Bench / MTS-Dialog-format loaders with hand-written synthetic
  fixtures.
- Rule-based clinical extractor: ConText-style negation / uncertainty / hypothetical / historical
  / family scoping, sectionizer, regex dose / frequency / route / vitals / laterality, dialogue
  context; optional LLM structured-extraction path.
- Normalisation: 71-drug lexicon with RxCUIs and brands, RxClass-style allergy classes,
  illustrative dose ranges for 47 drugs, unit conversion, cached RxNav client (off by default).
- Structured SOAP generation with per-statement `evidence_turn_ids`: offline template generator,
  live Anthropic generator, gold reference renderer.
- 13-rule deterministic checklist (`rules.py`, `rules.yaml` v1.0.0, `engine.py`) with a regex
  PHI scanner, and at least three clean and three violating fixtures per rule.
- Error-injection suite: eleven corruption types (the brief says ten and lists eleven), 300
  corrupted + 100 clean notes.

No evaluation numbers were recorded at this tag; the evaluation harness arrived in 1.0.0, and
its first run against rule set 1.0.0 is kept in `evals/results/metrics_rules_v1.0.0.json`.
