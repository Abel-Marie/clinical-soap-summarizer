# clinical-soap-summarizer
[![ci](https://github.com/Abel-Marie/clinical-soap-summarizer/actions/workflows/ci.yml/badge.svg)](https://github.com/Abel-Marie/clinical-soap-summarizer/actions/workflows/ci.yml)

Doctor–patient transcript in, structured SOAP note out — with every statement linked to the
transcript turns it came from, a **deterministic 13-rule safety checklist** that blocks dangerous
drafts (omitted drugs, 10× doses, mg↔mcg swaps, negation flips, laterality swaps, allergy
conflicts, PHI leaks), a clinician review UI, and a SHA-256 hash-chained audit log of every
decision.

> **Engineering demonstration on synthetic data only. Not a medical device.** No real patient
> data is used or needed anywhere in this repository, and every number below was measured on
> seeded synthetic encounters.

## Why

LLM-drafted clinical notes fail in a few specific, high-harm ways, and a busy reviewer skims past
exactly those. This project builds the guard-rail rather than the generator: generation is
allowed to be probabilistic; the gate is plain, versioned, unit-tested Python that compares the
note with the transcript and refuses to let a critical discrepancy through without a written
clinician override.

## Architecture

```mermaid
flowchart LR
    T[transcript<br/>speaker turns with IDs] --> EX[entity extraction<br/>ConText negation + regex,<br/>optional LLM structured output]
    EX --> NORM[normalize<br/>local RxNorm-style KB, optional RxNav client,<br/>units, frequencies]
    T --> GEN[SOAP generation<br/>structured output, evidence turn IDs per statement]
    NORM --> CHK
    GEN --> CHK[safety checklist<br/>13 deterministic, versioned rules]
    CHK --> REP[audit report<br/>PASS, NEEDS_REVIEW, BLOCKED]
    REP --> UI[clinician review UI<br/>accept, edit, reject]
    UI --> LOG[(hash-chained append-only audit log)]
```

| Package | What it does |
|---|---|
| `data/` | Seeded 200-encounter simulator with ground-truth fact IDs on every turn; ACI-Bench / MTS-Dialog-format loaders |
| `extract/` | ConText-style negation / uncertainty / hypothetical / family-history scoping, sectionizer, regex dose / frequency / vitals / laterality, dialogue (Q/A) context; optional LLM extraction |
| `normalize/` | 71-drug lexicon (brand → generic, RxCUI), RxClass-style allergy classes, illustrative daily dose ranges, unit conversion, cached RxNav client (off by default) |
| `generate/` | `SOAPNote` schema; offline template generator; live Anthropic generator; gold reference renderer |
| `checklist/` | `rules.py` (13 rules), `rules.yaml` (ID, severity, enabled, version), `engine.py`, PHI scanner |
| `audit/` | Gate enforcement for clinician decisions; hash-chained JSONL log with `verify_chain()` |
| `ui/` | Streamlit review app (optional extra) |
| `evals/` | Error injector, graders, runner, report |

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12. Everything runs offline.

```bash
make setup   # uv sync --all-groups
make data    # 200 synthetic encounters -> data/synthetic/encounters.jsonl
make test    # 226 tests
make run     # generate a note per encounter, gate it, append to data/runs/audit_log.jsonl
make eval    # metrics -> evals/results/metrics.json and report.md
```

Without `make`, run the underlying commands: `uv run python -m clinical_soap_summarizer.cli data`,
`uv run pytest`, `uv run python -m clinical_soap_summarizer.cli run`, `uv run python -m evals.run`.

Optional extras: `make setup-all` installs `anthropic` (live generation / extraction /
self-review, used only when `ANTHROPIC_API_KEY` is set and `CSS_GENERATOR=anthropic|auto`) and
`streamlit` (`make ui`). Model IDs are configuration (`CSS_ANTHROPIC_MODEL`, default
`claude-sonnet-5-5`; `claude-opus-5-5` and `claude-haiku-5-5` also work). See `.env.example`.

## Results

From `evals/results/metrics.json` (rule set v1.1.0, `make eval`). Synthetic data; dev seed 42,
held-out seed 7 (never inspected while changing rules); 200 encounters per seed; the injection
benchmark is 300 corrupted + 100 clean reference notes per seed. The generator is the offline
template generator — **no live LLM results are reported**.

### Generation quality

| Metric | Dev | Held-out |
|---|---|---|
| ROUGE-1 / ROUGE-2 / ROUGE-L F1 vs. gold reference note | 0.888 / 0.829 / 0.884 | 0.886 / 0.826 / 0.883 |
| Entity recall vs. reference note | 96.2% (2754/2863) | 96.6% (2763/2860) |
| Fact coverage vs. simulator ground truth | 96.9% (4004/4134) | 97.0% (3973/4095) |
| — medications fully correct (action, dose, unit, frequency) | 97.9% (458/468) | 98.0% (440/449) |
| — denied / absent findings | 89.6% (752/839) | 91.0% (772/848) |
| — vital signs | 100% (1000/1000) | 100% (1000/1000) |
| Generated notes with a ground-truth critical error | 11 | 11 |
| — of those, BLOCKED by the gate | 11/11 | 10/11 |
| Generated notes BLOCKED without such an error | 0 | 0 |

### Error-injection benchmark: deterministic checklist vs. self-review baseline (dev)

| Corruption | Target rule | Checklist: target rule fired | Simulated self-review* |
|---|---|---|---|
| Dropped medication | `MED-OMIT` | 28/28 | 1/28 |
| 10× dose | `DOSE-MISMATCH` | 28/28 | 28/28 |
| mg ↔ mcg swap | `DOSE-MISMATCH` | 28/28 | 0/28 |
| Frequency change | `DOSE-MISMATCH` | 27/27 | 1/27 |
| Negation flip | `NEGATION-FLIP` | 27/27 | 0/27 |
| Laterality flip | `LATERALITY` | 27/27 | 3/27 |
| Hallucinated medication | `MED-UNSUPPORTED` | 27/27 | 27/27 |
| Omitted allergy | `ALLERGY-OMIT` | 27/27 | 0/27 |
| Penicillin-class allergy conflict | `ALLERGY-CONFLICT` | 27/27 | 27/27 |
| Vital-sign mutation | `VITALS-MISMATCH` | 27/27 | 27/27 |
| Stop ↔ continue flip | `MED-ACTION` | 27/27 | 0/27 |
| **Corrupted notes flagged** | | **300/300** | **114/300 (38.0%)** |
| **Clean notes flagged** | | **0/100** | **0/100** |

Held-out: checklist 300/300 with 0/100 clean flagged; simulated self-review 119/300 with 3/100.
Per-rule recall and false-positive rates are in [`evals/results/report.md`](evals/results/report.md).

\* **The self-review baseline is simulated, not an LLM**: a lexical re-read of each statement
against the turns it cites (`evals/self_review.py`). It shows what citation-level self-checking
can and cannot see (it catches changed numbers and names; it is blind to negation, laterality,
unit swaps, action flips and omissions). A live LLM self-review is implemented
(`python -m evals.run --live N`) but was not run for these results.

### What changed between v0.1.0 and v1.0.0

The first harness run (rule set v1.0.0, `evals/results/metrics_rules_v1.0.0.json`) caught
298/300 injected errors but **blocked only 11 of 33** generated notes that had a real critical
error. The generator and the checklist share the extractor, so a transcript the extractor
misreads produces an error neither sees. Two such blind spots (patient self-corrections; a
brand name missing from the KB) and one rule gap were fixed — see
[`docs/findings.md`](docs/findings.md). The held-out seed then exposed the same failure with a
different unknown brand ("Vibramycin"), which is left unfixed and reported as the 10/11 above.

Disabling the extractor's dialogue context (ablation) drops fact coverage to 82.4% and lets 90
of 102 erroneous generated notes through the gate — the clearest measurement in the repo of how
much a "deterministic" checklist depends on its extractor.

## Design decisions

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-deterministic-safety-gate.md) | Generation is probabilistic; the safety gate is deterministic, versioned Python + YAML with per-rule tests |
| [0002](docs/adr/0002-bidirectional-entity-verification.md) | One extractor runs on transcript and note: omissions in one direction, unsupported claims in the other; generator-supplied structured fields are ignored |
| [0003](docs/adr/0003-turn-level-evidence-linking.md) | Every statement carries `evidence_turn_ids`; `EVIDENCE-LINK` checks they exist and share a concept |
| [0004](docs/adr/0004-severity-gating-and-hash-audit-log.md) | critical → BLOCKED, major → NEEDS_REVIEW; SHA-256 hash-chained append-only log; BLOCKED needs a written override |

Rules and their blind spots: [`docs/checklist-spec.md`](docs/checklist-spec.md). Governance:
[model card](docs/model-card.md), [NIST AI RMF risk register](docs/risk-register.md),
[human oversight SOP](docs/human-oversight-sop.md), [data provenance](docs/data-provenance.md),
[change control](docs/change-control.md). Design: [`docs/design.md`](docs/design.md).

## What is implemented here instead of a named library

| Named in the brief | Implemented as | Reason |
|---|---|---|
| medSpaCy ConText | Pure-Python ConText-style triggers / scopes / terminators (`extract/context.py`) | No spaCy model download; fully inspectable |
| Presidio | Regex recognisers for SSN, phone, email, MRN, DOB + header literals (`checklist/phi.py`) | No NER model; names other than the patient's are not detected |
| Live RxNav / RxClass | Local 71-drug KB and hand-curated classes; optional cached RxNav REST client, off by default | Offline reproducibility; RxCUIs illustrative, not re-verified |
| `pint` | Explicit unit table (mg/mcg/g, °F/°C, lb/kg) in `normalize/units.py` | A handful of exact conversions |
| `rouge-score` | ROUGE-1/2/L in `evals/graders.py` (no stemming) | Avoids NLTK; numbers differ slightly from stemmed `rouge-score` |
| Synthea | A Synthea-inspired simulator written for this repo | Needs dialogue + ground-truth fact IDs, which Synthea does not produce |
| LLM self-review baseline | Simulated lexical reviewer offline; LLM reviewer only with `--live` | CI and committed results must run offline |

## Limitations

- **Synthetic, in-distribution evaluation.** Simulator, lexicons, note templates and injector were
  written together; perfect injection scores mean the rules do what they were written for on the
  phrasing they were written for. Real speech, ASR errors and real LLM drafts are untested.
- **Shared extractor.** The offline generator and the checklist read the transcript the same way;
  anything the lexicon does not know (e.g. an unlisted brand) is invisible to both.
- **No finding-omission rule.** About 10% of denied symptoms and ~20% of family-history items are
  missing from generated notes and nothing flags it.
- **Illustrative knowledge.** The dose-range table and RxCUIs are for demonstration only.
- **Tamper-evident, not tamper-proof.** Truncating the end of the audit log is only detectable
  against an externally anchored head hash.
- **English, adult outpatient vocabulary only.**

## Licence

| Component | Licence |
|---|---|
| This repository (code, docs, synthetic fixtures) | MIT (`LICENSE`) |
| pydantic, pydantic-settings, PyYAML | MIT |
| anthropic SDK (optional `llm` extra) | Apache-2.0 |
| Streamlit (optional `ui` extra) | Apache-2.0 |
| ruff, mypy, pytest, pre-commit (dev) | MIT |
| ACI-Bench, MTS-Dialog | Not included or redistributed; loaders only. See each dataset's own licence |
