# Risk register (aligned with the NIST AI Risk Management Framework)

Structured around the four AI RMF 1.0 functions — **Govern, Map, Measure, Manage**. Likelihood
and impact are qualitative (L/M/H) judgements for a hypothetical deployment, not measured
values. Evidence references point at artifacts in this repository.

## Govern

| ID | Item | Status |
|---|---|---|
| G-1 | Accountability: rule set owned by a named clinical safety officer; engineering owns code | Documented (`change-control.md`) |
| G-2 | Every rule change is versioned, reviewed, tested, and re-benchmarked before release | Process in `change-control.md`; engine refuses mismatched `rules.yaml` / `rules.py` |
| G-3 | Human oversight is mandatory; BLOCKED notes need a written override | `human-oversight-sop.md`; enforced in `audit/logger.py::check_decision` |
| G-4 | Synthetic-only data policy for this repository | `data-provenance.md` |

## Map (context and risk identification)

| ID | Risk | Likelihood | Impact | Notes |
|---|---|---|---|---|
| R-1 | Medication omitted from the note | M | H | Seeded generator omissions are caught by `MED-OMIT`; omissions caused by extractor blind spots are not (see R-6) |
| R-2 | Wrong dose (10×, mg↔mcg, wrong frequency) | M | H | `DOSE-MISMATCH`, `DOSE-RANGE` |
| R-3 | Negation flipped ("denies chest pain" → "chest pain") | M | H | `NEGATION-FLIP`; depends on ConText scope rules |
| R-4 | Allergy omitted, or a drug from an allergic class prescribed | L-M | H | `ALLERGY-OMIT`, `ALLERGY-CONFLICT` (class map is hand-curated) |
| R-5 | Hallucinated drug or finding | M | H | `MED-UNSUPPORTED`, `EVIDENCE-LINK` |
| R-6 | **Correlated blind spots**: generator and checklist share the extractor, so a misread transcript yields an error neither sees | M | H | Measured: before the v1.1.0 fixes the gate blocked 11 of 33 dev notes with a critical error; the held-out seed still has 1 of 11 unblocked (unknown brand). Ablation without dialogue context: 12 of 102 blocked |
| R-7 | Automation bias: reviewers sign PASS notes without reading | H | H | PASS ≠ correct (model card); SOP requires reading the full note; no rule checks finding omissions |
| R-8 | Alert fatigue from false positives | M | M | Clean-note false-positive rate tracked per rule (0/100 dev, 0/100 held-out at v1.1.0; 4/100 and 3/100 at v1.0.0) |
| R-9 | PHI copied into the note body or logs | M | M | `PHI-SCAN` on statements; the audit log stores hashes, not note text |
| R-10 | Audit log edited or truncated | L | H | Hash chain + `verify_chain()`; tail truncation needs an external head-hash anchor |
| R-11 | Illustrative dose ranges mistaken for guidance | L | M | `major` severity only; labelled illustrative in code, YAML and docs |
| R-12 | Distribution shift: real speech, accents, ASR errors, other specialties | H | H | Not evaluated; all results are on the seeded simulator |
| R-13 | Live LLM path changes behaviour between model versions | M | M | Model ID is configuration; any change re-runs the benchmark (`change-control.md`) |

## Measure

| ID | Measurement | Where |
|---|---|---|
| M-1 | Per-rule recall on 300 injected errors, per-rule false-positive rate on 100 clean notes | `evals/results/report.md` |
| M-2 | Ground-truth audit of generated notes (block recall / precision) | `evals/results/report.md` |
| M-3 | Fact coverage by fact type | `evals/results/report.md` |
| M-4 | Held-out seed never used while changing rules | `evals/run.py` (`HOLDOUT_SEED`) |
| M-5 | Ablations (dialogue context) | `docs/findings.md` |
| M-6 | Reproducibility: CI recomputes metrics and fails on any difference | `.github/workflows/ci.yml` (`evals.run --check`) |

## Manage

| ID | Treatment | Residual risk |
|---|---|---|
| T-1 | Gate: critical → BLOCKED, major → NEEDS_REVIEW | Errors outside the 13 rules pass |
| T-2 | Self-correction handling and KB additions for observed blind spots (v1.1.0) | Unknown brands and unseen phrasing remain (held-out miss) |
| T-3 | Independent second extractor (e.g. the LLM extraction path) for bidirectional checks | Planned, not implemented in the gate |
| T-4 | Finding-omission rule (`FINDING-OMIT`) | Not implemented; ~10% of denied symptoms missing from generated notes go unflagged |
| T-5 | External anchoring of the audit head hash | Not implemented in the demo |
| T-6 | Pre-deployment validation on de-identified real transcripts under appropriate approvals | Out of scope for this repository |
