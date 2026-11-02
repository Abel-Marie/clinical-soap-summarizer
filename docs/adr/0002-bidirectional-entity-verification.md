# ADR 0002: Bidirectional entity verification

- Status: accepted
- Date: 2026-11-02

## Context

A note can be wrong in two directions: it can **omit** something said in the encounter (a
medication, an allergy) or **assert** something that was never said (a hallucinated drug, a
finding the patient denied). A generator that returns structured fields (`medications: [...]`)
next to prose offers a tempting shortcut — check the fields — but the prose is what a clinician
reads and signs, and nothing forces the fields and the prose to agree.

## Decision

- One extractor (`extract/clinical_ner.py`) runs on both the transcript and the note text.
- It produces the same typed entities on both sides: medications (normalised generic name,
  RxCUI, strength, unit, route, frequency, action), allergies (normalised substance, drug
  classes), findings (concept, negated, hypothetical, historical, experiencer, laterality,
  body site) and vitals.
- Rules compare the two sides:
  - transcript ⊄ note → omission (`MED-OMIT`, `ALLERGY-OMIT`)
  - note ⊄ transcript → unsupported claim (`MED-UNSUPPORTED`, unsupported vitals)
  - both present, attributes differ → mismatch (`DOSE-MISMATCH`, `MED-ACTION`,
    `NEGATION-FLIP`, `LATERALITY`, `VITALS-MISMATCH`)
- The checklist ignores any structured fields the generator emits.

## Consequences

- Hallucinations and omissions are caught with one extractor and one test suite.
- The checklist is only as good as the extractor. Where the generator *also* uses the extractor
  (the offline template generator does), their errors are correlated: an entity the extractor
  misses in the transcript is missing from both the note and the comparison. This is measured
  directly with simulator ground truth (fact coverage) and reported in `docs/findings.md`.
- Dialogue needs context the sentence-level extractor does not have (a doctor's question
  answered by "No."). The extractor carries question context from the previous turn.
