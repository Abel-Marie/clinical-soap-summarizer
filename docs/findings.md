# Findings — lab notebook

Every number below was produced by the evaluation harness (`python -m evals.run`, `make eval`)
and is copied from a committed artifact:

- `evals/results/metrics_rules_v1.0.0.json` — run with rule set v1.0.0, before the fixes below
- `evals/results/metrics.json` / `report.md` — run with rule set v1.1.0 (current)

**All data is synthetic.** 200 encounters from the seeded simulator (dev seed 42; held-out seed 7,
never inspected while changing rules or the lexicon). The injection benchmark is 300 corrupted +
100 clean *reference* notes per seed. The generator is the offline template generator; no live
LLM numbers are reported anywhere in this repository.

Metric definitions:

- **Fact coverage** — share of simulator ground-truth facts present in the generated note
  (medications need plan action + strength + unit + frequency to count as correct; findings need
  concept + polarity + laterality).
- **Ground-truth audit** — for each generated note, critical errors judged against the simulator
  ground truth (missing / unsupported / wrong-action / wrong-strength medication, missing allergy,
  flipped finding). *Block recall* = share of notes with such an error that the gate BLOCKED.
- **Target-rule recall** — share of injected corruptions where the rule aimed at that corruption
  fired. **Specificity** — share of clean reference notes that PASS.

## 2026-11-02 — v0.1.0 baseline (rule set v1.0.0)

| Metric | Dev (seed 42) | Held-out (seed 7) |
|---|---|---|
| ROUGE-1 / 2 / L F1 vs. reference | 0.884 / 0.823 / 0.880 | 0.880 / 0.819 / 0.877 |
| Fact coverage (overall) | 96.5% (3989/4134) | 96.5% (3951/4095) |
| Medications fully correct | 95.7% (448/468) | 95.1% (427/449) |
| Generated notes with a ground-truth critical error | 33 | 31 |
| ... of which BLOCKED (block recall) | 11 (33.3%) | 10 (32.3%) |
| Generated notes BLOCKED without such an error | 0 | 0 |
| Injection: target-rule recall | 99.3% (298/300) | 97.0% (291/300) |
| Injection: clean reference notes passing | 96.0% (96/100) | 97.0% (97/100) |

Observations

- The injection benchmark looked almost solved while the gate let two thirds of the generator's
  *own* critical errors through. The difference is where the errors come from: injected errors
  are edits the extractor can read; the generator's errors come from things the extractor
  misreads — and the checklist uses the same extractor (ADR 0002 predicted this).
- Dev error kinds that were not blocked (from the audit): 16 wrong-strength, 16 missing-medication.
  Tracing them gave two shared blind spots and one rule gap:

1. **Patient self-corrections.** "Um, 20 milligrams, no wait, 10 milligrams, at bedtime." The
   extractor kept both doses and the generator wrote the first. `DOSE-MISMATCH` accepts any dose
   that was said, so the wrong dose passed — the transcript did contain it.
2. **Unknown brand name.** The simulator sometimes says "Desyrel"; the KB did not list it as a
   trazodone brand. The generator never saw trazodone and left it out; `MED-OMIT` could not see
   it either. The same gap caused every clean-note false positive (4/100 dev, 3/100 held-out:
   `MED-UNSUPPORTED` + `EVIDENCE-LINK` on reference notes that correctly name trazodone).
3. **`MED-ACTION` skipped drugs without a stated decision** ("Everything else stays the same."),
   so flipping such a drug to "Stop" in the note went unnoticed (1 dev / 4 held-out `action_flip`
   misses).

## 2026-11-02 — Fixes (rule set v1.1.0)

- Extractor: doses before a self-correction cue (`no wait`, `sorry`, `I mean`, `actually`) are
  dropped when a dose follows the cue (`extract/clinical_ner.py::_doses`).
- KB: `Desyrel` added as a trazodone brand (`normalize/drugs.yaml` v1.1.0). Only the brand seen
  failing on dev was added.
- Rule: `MED-ACTION` treats "discussed, no decision" as an implied `continue`; any other Plan
  action for that drug is flagged. Rule set bumped to v1.1.0 (`docs/change-control.md`).

| Metric | Dev v1.0.0 → v1.1.0 | Held-out v1.0.0 → v1.1.0 |
|---|---|---|
| Fact coverage (overall) | 96.5% → 96.9% (4004/4134) | 96.5% → 97.0% (3973/4095) |
| Medications fully correct | 95.7% → 97.9% (458/468) | 95.1% → 98.0% (440/449) |
| Notes with a ground-truth critical error | 33 → 11 | 31 → 11 |
| Block recall on those notes | 33.3% → 100% (11/11) | 32.3% → 90.9% (10/11) |
| Injection: target-rule recall | 99.3% → 100% (300/300) | 97.0% → 100% (300/300) |
| Injection: clean notes passing | 96.0% → 100% (100/100) | 97.0% → 100% (100/100) |

- The held-out miss is the same failure mode with a different brand: "Vibramycin" (doxycycline)
  is not in the KB, so the generator omitted a newly started antibiotic and the checklist could
  not notice (E0041). The dev-driven KB fix was specific, not general — exactly what a held-out
  seed is for. It is left unfixed so the result stays honest; any brand outside the KB will do
  this on real data.
- The remaining 11 dev errors are the generator's seeded omissions (missing medication in 10
  notes, missing allergy in 2; one note has both); all are BLOCKED by `MED-OMIT` / `ALLERGY-OMIT`.

## 2026-11-02 — Deterministic checklist vs. self-review baseline (v1.1.0)

The self-review baseline in these results is **simulated** (`evals/self_review.py`): a lexical
re-read of each statement against the turns it cites, with brand/synonym normalisation. It is a
stand-in for "the generator re-checks its own citations", not a measurement of an LLM. A live
LLM self-review exists (`--live`) but was not run for these results.

| Corruption | Checklist (target rule) | Simulated self-review (dev) |
|---|---|---|
| drop_medication | 28/28 | 1/28 |
| dose_10x | 28/28 | 28/28 |
| mg_mcg_swap | 28/28 | 0/28 |
| frequency_change | 27/27 | 1/27 |
| negation_flip | 27/27 | 0/27 |
| laterality_flip | 27/27 | 3/27 |
| hallucinated_medication | 27/27 | 27/27 |
| omit_allergy | 27/27 | 0/27 |
| allergy_conflict | 27/27 | 27/27 |
| vital_mutation | 27/27 | 27/27 |
| action_flip | 27/27 | 0/27 |
| **All corrupted notes flagged** | **300/300** | **114/300 (38.0%)** |
| Clean notes flagged | 0/100 | 0/100 |

- Statement-level re-reading catches what changes a *token* (numbers, drug names) and misses
  what changes *meaning with the same tokens* (negation, laterality, mg↔mcg, stop vs. continue)
  and everything that is *absent* (omissions). Held-out: 119/300 (39.7%) with 3/100 clean flagged.
- Harness bug found on the way: the first version tokenised `SpO2` into the number `2` and
  flagged 100/100 clean notes. Fixed before either results file was produced.

## 2026-11-02 — Ablation: no dialogue context (dev, v1.1.0)

Disabling question/answer propagation in the extractor (bare "No." to "Any fevers?", allergy
answers after "Any drug allergies?", doses given in reply to "What dose of the X?") — the same
extractor then drives both generator and checklist:

| Metric | With context | Without |
|---|---|---|
| Fact coverage (overall) | 96.9% (4004/4134) | 82.4% (3405/4134) |
| Denied findings covered | 89.6% (752/839) | 59.0% (495/839) |
| Allergies / NKDA covered | 99.1% (212/214) | 29.9% (64/214) |
| Generated notes with a ground-truth critical error | 11 | 102 |
| ... BLOCKED | 11 | 12 |
| Clean reference notes passing | 100% (100/100) | 28.0% (28/100) |

Without dialogue context the generator drops most allergies, and the checklist — reading the
same transcript the same way — does not notice: 90 notes with a critical error pass the gate.
This is the strongest evidence in the repo that a "deterministic" checklist is only as
independent as its extractor.

## What these numbers do not show

- **In-distribution by construction.** The simulator, the extractor lexicon, the note templates
  and the injector were written together. 100% target-rule recall means the rules do what they
  were written for on phrasing they were written for; it says little about real speech or real
  LLM output.
- **Omissions that no rule checks.** About 10% of denied symptoms and 20% of family-history items
  are missing from generated notes (dev: 752/839 and 43/54 covered); no v1 rule targets finding
  omissions, so these never affect the gate.
- **ROUGE is not safety.** ROUGE-L 0.884 on notes that sometimes omit a drug; the ACI-Bench-format
  fixture (3 hand-written notes, different style) scores ROUGE-L 0.620 with the same generator.
