# Model card: clinical-soap-summarizer

> Engineering demonstration on synthetic data. Not a medical device, not clinical decision
> support, not validated for any clinical use. No real patient data has been used.

## System overview

| Component | Kind | Version |
|---|---|---|
| Note generator (default) | `template-v1`: deterministic rule-based extraction + paraphrase templates | 0.x |
| Note generator (optional) | Anthropic Messages API with a Pydantic output schema; default model `claude-sonnet-5-5` (configurable: `claude-opus-5-5`, `claude-haiku-5-5`) | live only |
| Extractor | Rule-based (ConText-style negation, lexicons, regex dose / vitals / laterality) | lexicon `drugs.yaml` v1.1.0 |
| Safety checklist | 13 deterministic rules | rule set v1.1.0 |
| Audit log | SHA-256 hash-chained JSONL | — |

The checklist, not the generator, is the safety-relevant component. It does not use a model.

## Intended use

- Demonstrate how a deterministic gate, turn-level evidence and an audit trail can sit around a
  probabilistic note generator.
- Benchmark rule changes against seeded synthetic data and an error-injection suite.

## Out-of-scope use

- Any use with real patients, real transcripts, or real clinical decisions.
- Treating the illustrative dose-range table as dosing guidance.
- Treating a `PASS` as evidence that a note is correct. `PASS` means "none of 13 specific
  checks fired".

## Inputs and outputs

- Input: a diarised transcript (doctor / patient turns with integer turn IDs).
- Output: a `SOAPNote` (Subjective, Objective, Assessment, Plan) whose statements each carry
  `evidence_turn_ids`, plus a `ChecklistReport` (flags with rule ID, severity, statement and turn
  IDs) and a gate status: `PASS`, `NEEDS_REVIEW`, or `BLOCKED`.

## Evaluation data

Synthetic only: 200 encounters per seed from `data/synthea_simulator.py` (dev seed 42, held-out
seed 7), each with ground-truth fact IDs on every turn; an injection benchmark of 300 corrupted +
100 clean reference notes per seed; three hand-written ACI-Bench-format fixture notes. See
`docs/data-provenance.md`.

## Performance (rule set v1.1.0, from `evals/results/metrics.json`)

| Metric | Dev | Held-out |
|---|---|---|
| Template generator ROUGE-L F1 vs. reference note | 0.884 | 0.883 |
| Fact coverage vs. ground truth | 96.9% | 97.0% |
| Generated notes with a ground-truth critical error that were BLOCKED | 11/11 | 10/11 |
| Injected errors caught by the targeted rule | 300/300 | 300/300 |
| Clean reference notes passing | 100/100 | 100/100 |
| Simulated self-review baseline: corrupted notes flagged | 114/300 | 119/300 |

The pre-fix baseline (rule set v1.0.0) and the reasons for each change are in
`docs/findings.md`. The self-review baseline is a lexical heuristic, not an LLM.

## Known limitations

- **Shared extractor.** The offline generator and the checklist read the transcript with the same
  extractor; anything it cannot read is invisible to both (held-out example: an unknown brand,
  "Vibramycin", leads to an omitted antibiotic that passes the gate).
- **In-distribution evaluation.** Simulator, lexicons, templates and injector were written
  together; real speech and real LLM output will be harder.
- **No finding-omission rule.** Missing denied symptoms or family history do not affect the gate.
- **English only, adult only, outpatient primary-care vocabulary.**
- **Illustrative knowledge base.** ~70 drugs; RxCUIs and dose ranges not verified against live
  sources in this build.

## Ethical considerations

Errors in clinical notes harm patients. The design assumes the generator is wrong some of the
time, puts a clinician decision after every note, and records overrides. The simulated patients
are fictional; identifiers use reserved fictional phone ranges.
