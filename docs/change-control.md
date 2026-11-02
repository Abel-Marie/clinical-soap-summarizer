# Change control

Applies to anything that can change a gate decision: rules (`checklist/rules.py`,
`rules.yaml`), the extractor and its lexicons (`extract/`, `normalize/*.yaml`), the generator
prompt or model ID, and severity mappings.

## Roles

| Role | Responsibility |
|---|---|
| Clinical safety officer | Approves any change to rule logic, severity, or enabled flags |
| Engineering owner | Implements, tests, benchmarks, and documents the change |
| Reviewer (second engineer) | Reviews code and the before/after benchmark |

## Procedure

1. **Change request** — what is wrong, with examples (encounter IDs, note hashes, override
   statistics, or benchmark misses).
2. **Implement** with at least one new regression fixture that fails before and passes after.
3. **Version**
   - rule logic / severity / enabled flag → bump `rules.yaml` `version` (minor for new behaviour,
     major for removed rules or changed severities);
   - lexicon or KB data → bump the file's `version`.
4. **Benchmark** — `make test` and `make eval`; attach the diff of `evals/results/metrics.json`.
   A change may not reduce any rule's recall or raise any rule's false-positive rate on the
   held-out seed without explicit sign-off.
5. **Record** the change below and in `CHANGELOG.md`; add a dated entry to `docs/findings.md`.
6. **Release** — tag; the audit log records the rule-set version and `rules.yaml` SHA-256 on
   every gate decision, so decisions made before and after the change stay distinguishable.

## Log

| Date | Rule set | Change | Evidence |
|---|---|---|---|
| 2026-11-02 | 1.0.0 | Initial 13 rules | `evals/results/metrics_rules_v1.0.0.json` |
| 2026-11-02 | 1.1.0 | `MED-ACTION`: discussed drug with no stated decision implies `continue` | 1 dev / 4 held-out `action_flip` misses at 1.0.0 → 0 / 0; fixture `MED-ACTION-violation-stop-without-any-stated-decision` |
| 2026-11-02 | (extractor) | Self-correction cue handling for doses | dev ground-truth audit: wrong-strength errors 16 → 0 |
| 2026-11-02 | drugs.yaml 1.1.0 | Add brand `Desyrel` → trazodone | clean-note false positives 4/100 → 0/100 (dev) |
