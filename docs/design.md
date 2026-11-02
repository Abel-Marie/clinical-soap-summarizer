# Design: Clinical SOAP Note Summarizer + Deterministic Safety Checklist

> Engineering demonstration on synthetic data. Not a medical device and not clinical decision
> support. No real patient data is used or supported.

## Problem

Ambient-documentation tools turn a recorded doctor–patient conversation into a draft clinical
note. The draft is produced by a probabilistic generator (an LLM in production), so it can drop a
medication, change a dose by a factor of ten, swap `mg` for `mcg`, turn "denies chest pain" into
"chest pain", flip left and right, or invent a drug that was never discussed. These are the
errors that harm patients, and they are also the errors a busy reviewer skims past.

This project builds the guard-rail around the generator rather than the generator itself:

1. Generate a structured SOAP note where every statement cites the transcript turns it came from.
2. Run a **deterministic**, versioned 13-rule checklist over the draft.
3. Gate the note: `BLOCKED` (any critical flag), `NEEDS_REVIEW` (any major flag) or `PASS`, and
   record every decision — including clinician overrides with a written reason — in a
   tamper-evident audit log.

## Users

| User | Need |
|---|---|
| Reviewing clinician | See the draft next to the transcript, jump from a statement to its evidence turns, see why a note was blocked, accept / edit / reject with a reason |
| Clinical safety officer | A fixed, readable rule set with versions, severities and tests; evidence that each rule catches what it claims |
| Engineering / ML team | A reproducible benchmark that every generator or rule change is measured against |
| Auditor / compliance | An append-only log that shows who decided what, on which rule-set version, and proves it was not edited |

## Non-goals

- No diagnosis, triage, or treatment recommendation. The checklist compares note against
  transcript; it never judges whether the clinical plan is correct (the one exception, the
  illustrative dose-range table, is labelled as such and is `major`, not `critical`).
- No speech-to-text. Input is an already-diarised transcript with speaker labels and turn IDs.
- No EHR integration, no FHIR write-back, no authentication / authorisation in the demo UI.
- No real patient data, no clinical validation. Every number in this repo is measured on
  synthetic encounters.

## Data

| Source | Use | Notes |
|---|---|---|
| Seeded encounter + transcript simulator (`data/synthea_simulator.py`) | Main benchmark: 200 encounters | Synthea-style structured encounters (patient, active meds with RxNorm CUIs, allergies, conditions, vitals, medication changes) rendered into multi-turn dialogue with disfluencies, uncertainty, negations, and ground-truth fact IDs on every turn. Written for this repo; it does not run the Synthea Java tool. |
| ACI-Bench-format fixture (`data/fixtures/aci_bench_sample.csv`) | Loader + format compatibility | Small hand-written synthetic sample in the ACI-Bench column layout (`[doctor]` / `[patient]` dialogue + reference note). Not copied from the dataset. |
| MTS-Dialog-format fixture (`data/fixtures/mts_dialog_sample.csv`) | Loader + format compatibility | Small hand-written synthetic sample in the MTS-Dialog layout (`Doctor:` / `Patient:` dialogue + section header/text). Not copied from the dataset. |

Real ACI-Bench / MTS-Dialog files can be dropped into `data/fixtures/` and read by the same
loaders, but nothing in the build or the evaluation depends on them.

## Architecture

```
transcript (turns with IDs)
  ├─► extract (ConText negation, sectionizer, regex vitals / dose / frequency / laterality)
  │      └─► normalize (local RxNorm-style KB, brand→generic, RxClass-style allergy classes,
  │                      illustrative dose ranges, unit + frequency normalisation)
  ├─► generate (structured SOAPNote; every statement carries evidence_turn_ids)
  │
  └─► checklist (13 deterministic rules; extraction run on BOTH transcript and note)
         └─► gate (PASS / NEEDS_REVIEW / BLOCKED) ─► review UI ─► hash-chained audit log
```

Packages under `src/clinical_soap_summarizer/`:

| Package | Responsibility |
|---|---|
| `data/` | Pydantic transcript / encounter schema, ACI-Bench + MTS-Dialog loaders, seeded simulator |
| `extract/` | Rule-based clinical extraction (pure Python, ConText-style); optional LLM extraction path |
| `normalize/` | Drug lexicon + RxNorm-style KB, RxClass-style classes, dose ranges, units, cached RxNav client |
| `generate/` | `SOAPNote` schema, offline template generator, live Anthropic generator, gold reference renderer |
| `checklist/` | `rules.py` (13 rules), `rules.yaml` (id, severity, enabled, version), `engine.py` |
| `audit/` | Report builder, gate, SHA-256 hash-chained append-only JSONL log with `verify_chain()` |
| `ui/` | Streamlit clinician review app (optional extra) |

`evals/` (repo root) holds the error injector, graders, and the evaluation runner.

### Key design choices

1. **Generation is probabilistic; the gate is deterministic** (ADR 0001). The checklist is plain
   Python with no model calls, so the same note and transcript always produce the same flags,
   and every rule has unit tests with positive and negative fixtures.
2. **Bidirectional extraction** (ADR 0002). The same extractor runs on the transcript and on the
   note. "In transcript, missing from note" is an omission; "in note, absent from transcript"
   is an unsupported claim. The checklist does *not* trust structured fields emitted by the
   generator — it re-reads the note text, because an LLM can emit a correct-looking field next
   to wrong prose.
3. **Turn-level evidence** (ADR 0003). Every statement carries `evidence_turn_ids: list[int]`.
   The `EVIDENCE-LINK` rule checks that the cited turns exist and share at least one clinical
   concept with the statement; the UI uses the links to highlight evidence.
4. **Severity gating and a hash-chained log** (ADR 0004). `critical` → `BLOCKED`, `major` →
   `NEEDS_REVIEW`, `minor` → `PASS`. A `BLOCKED` note can only be signed with a written override
   reason. Every gate result and every clinician decision is appended to a JSONL log where each
   entry's SHA-256 hash covers the previous entry's hash.

### Offline-first

Everything runs offline (`make setup data test eval`). The live Anthropic path is optional and
is used only when `ANTHROPIC_API_KEY` is set and `CSS_GENERATOR=anthropic|auto`; tests mock it.
Libraries that would need model downloads are deliberately replaced by small, inspectable
pure-Python implementations:

| Named in the brief | What this repo does instead | Why |
|---|---|---|
| medSpaCy / ConText | A ConText-style trigger/scope/terminator algorithm in `extract/context.py` | No spaCy model download; behaviour is fully visible and unit-tested |
| Presidio | Regex PHI scanner in `checklist/phi.py` | Same patterns Presidio's regex recognisers use for SSN / phone / email; no NER model |
| Live RxNav / RxClass | Local cached KB (~50 drugs) + optional RxNav REST client (off by default) | Offline reproducibility; RxCUIs are illustrative ingredient-level codes |
| `pint` | A small explicit unit table (`mg`, `mcg`, `g`, `mL`, `units`, °F/°C, lb/kg) | Only a handful of conversions are needed and they must be exact |
| `rouge-score` | A small ROUGE-1/2/L implementation in `evals/graders.py` | Avoids an NLTK dependency; tested against hand-computed values |

## Evaluation plan

All on synthetic data, reproducible from `CSS_SEED`:

| Question | Metric |
|---|---|
| Is the generated note close to a reference note? | ROUGE-1 / 2 / L F1 against a gold note rendered from the simulator's ground truth |
| Does the note contain the clinical entities? | Entity recall (medications, allergies, findings, vitals) |
| Does the note contain the ground-truth facts? | Fact coverage using the simulator's fact IDs, by fact type |
| Does each rule catch the error it targets? | Per-rule recall on an error-injection benchmark: 300 corrupted + 100 clean reference notes |
| Does it cry wolf? | Per-rule false-positive rate on the 100 clean notes; gate distribution on clean notes |
| Is a deterministic checklist better than asking the model to check itself? | Detection rate per corruption type: checklist vs. a self-review baseline |

Offline, the self-review baseline is a **simulated** reviewer (a lexical-support heuristic, not
an LLM); a live LLM self-review runs only with an API key. Results are labelled accordingly.

## Risks

| Risk | Mitigation |
|---|---|
| Extractor blind spots shared by generator and checklist (correlated errors) | Measure fact coverage against simulator ground truth, which neither component sees; report undetected errors explicitly |
| Rules over-fire and reviewers learn to ignore them | Track false-positive rate per rule on clean notes; severity tiers; `enabled` flag per rule in `rules.yaml` |
| Synthetic dialogue is easier than real speech | Simulator adds disfluencies, number words, Q/A negation, self-corrections, family history, hypotheticals; findings call out the gap |
| Illustrative dose ranges mistaken for clinical guidance | Rule is `major` not `critical`; table labelled illustrative everywhere |
| Audit log edited after the fact | SHA-256 chain + `verify_chain()`; head hash can be anchored externally (truncation of the tail is otherwise undetectable) |
| PHI leaking into note body | `PHI-SCAN` rule; header fields are the only allowed location |
