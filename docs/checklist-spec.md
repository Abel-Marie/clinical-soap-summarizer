# Safety checklist specification (rule set v1.1.0)

Source of truth: `src/clinical_soap_summarizer/checklist/rules.yaml` (ID, severity, enabled,
version) and `rules.py` (logic). This document explains what each rule compares. All rules read
entities extracted from the **note text** and from the **transcript** with the same extractor
(ADR 0002); none trusts structured fields supplied by the generator.

Gate: any `critical` flag → `BLOCKED`; else any `major` → `NEEDS_REVIEW`; else `PASS` (`minor`
flags are shown but do not gate).

| ID | Severity | Compares | Fires when | Known blind spots |
|---|---|---|---|---|
| `MED-OMIT` | critical | transcript drugs vs. note drugs (generic or RxCUI) | a drug mentioned in the transcript is absent from the note | drug names the lexicon does not know (both sides miss them) |
| `MED-UNSUPPORTED` | critical | note drugs vs. transcript drugs | a note drug was never mentioned | same lexicon dependency, inverted: a correct note naming an unknown brand's generic is flagged |
| `MED-ACTION` | critical | last stated transcript decision vs. last Plan action per drug | actions differ; a stated decision is missing from the Plan; or (v1.1.0) a drug with no stated decision gets a Plan action other than `continue` | decisions phrased without a recognised verb |
| `DOSE-MISMATCH` | critical | every note strength / unit / frequency / route vs. the set stated in the transcript for that drug | a note dose matches no stated dose after mg/mcg/g conversion (labelled `10x error`, `mg/mcg swap`, `1000x error`, or `strength mismatch`); a frequency or explicit route differs | the note picking the *wrong one* of several doses that were all said (mitigated for self-corrections in v1.1.0) |
| `DOSE-RANGE` | major | note dose × frequency vs. illustrative daily range table (`normalize/dose_ranges.yaml`, ~47 drugs) | daily total outside the range | drugs not in the table; mL / unit-dosed drugs |
| `ALLERGY-OMIT` | critical | transcript allergens vs. note allergens | an allergen is missing from the note | allergens outside the lexicon |
| `ALLERGY-CONFLICT` | critical | Plan drugs (not stopped) vs. allergens from transcript ∪ note, via `normalize/rxclass.yaml` | a Plan drug is the allergen or shares a class with it | classes not in the hand-curated map; cross-reactivity (e.g. penicillin ↔ cephalosporin) is deliberately not flagged |
| `NEGATION-FLIP` | critical | asserted polarity per finding concept (questions, hypotheticals, family history, historical excluded) | the note's polarity for a concept was never stated in the transcript | concepts outside the lexicon; negation scopes ConText does not model |
| `VITALS-MISMATCH` | major | BP, HR, temperature (°F/°C, ±0.15 °F), SpO2, weight (lb/kg, ±1 lb) | a note value matches no transcript value, or a vital in the note was never stated | vitals phrased without a recognised keyword |
| `LATERALITY` | major | laterality per finding / condition concept | the note's side was never stated for that concept | concepts whose side is only implied |
| `EVIDENCE-LINK` | major | statement concepts vs. concepts in its cited turns | no citation; a non-existent turn ID; or no cited turn shares a concept (content-word overlap for statements without entities) | citing a relevant turn while misstating it — that is for the content rules |
| `PHI-SCAN` | major | regexes for SSN, phone, email, MRN, DOB, plus literal header MRN / DOB / patient name, over statement text only | any hit in a statement | names other than the header name; free-text addresses |
| `SECTION-COMPLETE` | minor | sections and Plan statements | a section is empty, or a Plan statement has no follow-up timeframe or instruction | — |

## Testing requirements

- At least three clean and three violating fixtures per rule (`tests/test_checklist_rules.py`;
  the suite asserts this).
- The engine refuses to start if `rules.yaml` and `rules.py` disagree.
- Every release re-runs `make eval`; recall and false-positive rate per rule are compared with
  the previous `evals/results/metrics.json` (`change-control.md`).

## Version history

| Version | Change |
|---|---|
| 1.0.0 | Initial 13 rules |
| 1.1.0 | `MED-ACTION`: a discussed drug with no stated decision implies `continue` |
