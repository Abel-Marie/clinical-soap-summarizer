"""Evaluation harness: ``python -m evals.run`` (``make eval``).

Runs, fully offline and seeded:

1. **Generation** — the template generator on every simulated encounter, scored against the gold
   reference note (ROUGE-1/2/L F1, entity recall) and against simulator ground truth (fact
   coverage). The checklist gates every generated note, and each gate decision is compared with a
   ground-truth audit of critical errors.
2. **Error injection** — 300 corrupted + 100 clean reference notes: detection per corruption
   type, per-rule recall and false-positive rate, note-level sensitivity / specificity.
3. **Baseline** — the same 400 notes through a simulated self-review (lexical heuristic, *not* an
   LLM; see ``evals/self_review.py``).
4. **Ablation** — extractor without dialogue (question/answer) context.
5. **Held-out seed** — generation + injection repeated on a second simulator seed that was never
   inspected while developing rules.

Results go to ``evals/results/metrics.json`` and ``evals/results/report.md``. ``--check``
recomputes and fails if the committed metrics differ (used in CI). ``--live N`` additionally
runs the Anthropic generator and an LLM self-review on N encounters when ``ANTHROPIC_API_KEY`` is
set; those numbers are reported separately and are not part of the committed results.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from clinical_soap_summarizer.checklist import ChecklistEngine, load_ruleset
from clinical_soap_summarizer.config import REPO_ROOT, get_settings
from clinical_soap_summarizer.data import load_aci_bench, simulate
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.extract.clinical_ner import ClinicalExtractor, default_extractor
from clinical_soap_summarizer.generate import (
    SOAPGenerator,
    SOAPNote,
    TemplateSOAPGenerator,
    header_for,
    render_reference,
)
from evals import graders
from evals.error_injector import CORRUPTIONS, EXPECTED_RULE, InjectedNote, build_benchmark
from evals.report import render_report
from evals.self_review import SimulatedSelfReviewer

RESULTS_DIR = REPO_ROOT / "evals" / "results"
DEV_SEED = 42
HOLDOUT_SEED = 7
INJECTION_SEED = 2026


def _r(x: float) -> float:
    return round(x, 4)


def _ratio(num: int, den: int) -> dict[str, Any]:
    return {"n": num, "of": den, "rate": _r(num / den) if den else None}


def _extract_note(extractor: ClinicalExtractor, note: SOAPNote) -> Any:
    return extractor.extract_statements((st.statement_id, st.text) for _, st in note.statements())


# --------------------------------------------------------------------------- generation
def eval_generation(
    encounters: Sequence[Encounter],
    generator: SOAPGenerator,
    engine: ChecklistEngine,
    extractor: ClinicalExtractor,
) -> dict[str, Any]:
    r1 = r2 = rl = 0.0
    recall: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    coverage = graders.Coverage()
    status: Counter[str] = Counter()
    confusion: Counter[str] = Counter()
    error_kinds: Counter[str] = Counter()
    rules: Counter[str] = Counter()
    for enc in encounters:
        ref = render_reference(enc)
        note = generator.generate(enc.transcript, header_for(enc))
        r1 += graders.rouge_n(ref.body_text(), note.body_text(), 1).f1
        r2 += graders.rouge_n(ref.body_text(), note.body_text(), 2).f1
        rl += graders.rouge_l(ref.body_text(), note.body_text()).f1
        rx, nx = _extract_note(extractor, ref), _extract_note(extractor, note)
        for kind, (hit, tot) in graders.entity_recall(rx, nx).items():
            recall[kind][0] += hit
            recall[kind][1] += tot
        coverage.merge(graders.fact_coverage(enc, note, nx, extractor))
        report = engine.run(enc.transcript, note)
        status[report.status] += 1
        rules.update(report.fired())
        errors = graders.critical_errors(enc, note, nx)
        for e in errors:
            error_kinds[e.split(" ")[0] + " " + e.split(" ")[1]] += 1
        has_err = bool(errors)
        blocked = report.status == "BLOCKED"
        confusion[
            f"{'error' if has_err else 'no_error'}|{'blocked' if blocked else 'not_blocked'}"
        ] += 1
    n = len(encounters)
    total_hit = sum(v[0] for v in recall.values())
    total = sum(v[1] for v in recall.values())
    cov_all = sum(coverage.covered.values()), sum(coverage.total.values())
    tp, fn = confusion["error|blocked"], confusion["error|not_blocked"]
    fp, tn = confusion["no_error|blocked"], confusion["no_error|not_blocked"]
    return {
        "n_notes": n,
        "rouge": {"rouge1_f1": _r(r1 / n), "rouge2_f1": _r(r2 / n), "rougeL_f1": _r(rl / n)},
        "entity_recall": {
            **{k: _ratio(v[0], v[1]) for k, v in sorted(recall.items())},
            "overall": _ratio(total_hit, total),
        },
        "fact_coverage": {
            **{k: _ratio(coverage.covered[k], coverage.total[k]) for k in sorted(coverage.total)},
            "overall": _ratio(*cov_all),
        },
        "gate": dict(sorted(status.items())),
        "rules_fired": dict(sorted(rules.items())),
        "ground_truth_audit": {
            "notes_with_critical_error": tp + fn,
            "error_kinds": dict(sorted(error_kinds.items())),
            "confusion": {
                "error_blocked": tp,
                "error_not_blocked": fn,
                "clean_blocked": fp,
                "clean_not_blocked": tn,
            },
            "block_recall": _r(tp / (tp + fn)) if tp + fn else None,
            "block_precision": _r(tp / (tp + fp)) if tp + fp else None,
        },
    }


# --------------------------------------------------------------------------- injection
def eval_injection(
    encounters: Sequence[Encounter], items: Sequence[InjectedNote], engine: ChecklistEngine
) -> dict[str, Any]:
    by_id = {e.encounter_id: e for e in encounters}
    reviewer = SimulatedSelfReviewer()
    detected: Counter[str] = Counter()
    any_flag: Counter[str] = Counter()
    review_detected: Counter[str] = Counter()
    totals: Counter[str] = Counter()
    clean_rule_fp: Counter[str] = Counter()
    gate: dict[str, Counter[str]] = {"corrupted": Counter(), "clean": Counter()}
    misses: list[dict[str, str]] = []
    for item in items:
        enc = by_id[item.encounter_id]
        report = engine.run(enc.transcript, item.note)
        review = reviewer.review(enc.transcript, item.note)
        totals[item.corruption] += 1
        group = "clean" if item.corruption == "clean" else "corrupted"
        gate[group][report.status] += 1
        if item.corruption == "clean":
            clean_rule_fp.update(report.fired())
            if review.raised:
                review_detected["clean"] += 1
            if report.status != "PASS":
                any_flag["clean"] += 1
            continue
        if item.expected_rule in report.fired():
            detected[item.corruption] += 1
        else:
            misses.append(
                {
                    "note_id": item.note_id,
                    "corruption": item.corruption,
                    "description": item.description,
                    "fired": ",".join(sorted(report.fired())) or "-",
                }
            )
        if report.status != "PASS":
            any_flag[item.corruption] += 1
        if review.raised:
            review_detected[item.corruption] += 1

    n_clean = totals["clean"]
    per_corruption = {
        c: {
            "n": totals[c],
            "expected_rule": EXPECTED_RULE[c],
            "expected_rule_fired": _ratio(detected[c], totals[c]),
            "gate_not_pass": _ratio(any_flag[c], totals[c]),
            "simulated_self_review": _ratio(review_detected[c], totals[c]),
        }
        for c in CORRUPTIONS
    }
    rules = [r.id for r in load_ruleset().rules]
    per_rule = {}
    for rule_id in rules:
        targeted = [c for c in CORRUPTIONS if EXPECTED_RULE[c] == rule_id]
        n_t = sum(totals[c] for c in targeted)
        per_rule[rule_id] = {
            "recall": _ratio(sum(detected[c] for c in targeted), n_t) if n_t else None,
            "false_positive_rate": _ratio(clean_rule_fp[rule_id], n_clean),
        }
    n_corr = sum(totals[c] for c in CORRUPTIONS)
    return {
        "n_corrupted": n_corr,
        "n_clean": n_clean,
        "per_corruption": per_corruption,
        "per_rule": per_rule,
        "checklist": {
            "expected_rule_recall": _ratio(sum(detected.values()), n_corr),
            "sensitivity_not_pass": _ratio(sum(any_flag[c] for c in CORRUPTIONS), n_corr),
            "specificity_clean_pass": _ratio(n_clean - any_flag["clean"], n_clean),
            "gate_corrupted": dict(sorted(gate["corrupted"].items())),
            "gate_clean": dict(sorted(gate["clean"].items())),
        },
        "simulated_self_review": {
            "detection": _ratio(sum(review_detected[c] for c in CORRUPTIONS), n_corr),
            "clean_flagged": _ratio(review_detected["clean"], n_clean),
        },
        "misses": misses,
    }


def eval_aci_fixture(generator: SOAPGenerator) -> dict[str, Any]:
    samples = load_aci_bench(REPO_ROOT / "data" / "fixtures" / "aci_bench_sample.csv")
    scores = []
    for sample in samples:
        hyp = generator.generate(sample.transcript).body_text()
        ref = sample.reference_note
        scores.append(
            (
                graders.rouge_n(ref, hyp, 1).f1,
                graders.rouge_n(ref, hyp, 2).f1,
                graders.rouge_l(ref, hyp).f1,
            )
        )
    n = len(scores)
    return {
        "n_notes": n,
        "rouge1_f1": _r(sum(s[0] for s in scores) / n),
        "rouge2_f1": _r(sum(s[1] for s in scores) / n),
        "rougeL_f1": _r(sum(s[2] for s in scores) / n),
    }


def evaluate_seed(seed: int, n: int, *, ablation: bool) -> dict[str, Any]:
    encounters = simulate(n, seed)
    engine = ChecklistEngine()
    extractor = default_extractor()
    out: dict[str, Any] = {
        "seed": seed,
        "n_encounters": n,
        "generation": eval_generation(
            encounters, TemplateSOAPGenerator(seed=seed), engine, extractor
        ),
    }
    items = build_benchmark(encounters, 300, 100, INJECTION_SEED)
    out["injection"] = eval_injection(encounters, items, engine)
    if ablation:
        no_ctx = ClinicalExtractor(dialogue_context=False)
        abl_engine = ChecklistEngine(extractor=no_ctx)
        gen = TemplateSOAPGenerator(extractor=no_ctx, seed=seed)
        abl = eval_generation(encounters, gen, abl_engine, no_ctx)
        abl_inj = eval_injection(encounters, items, abl_engine)
        out["ablation_no_dialogue_context"] = {
            "fact_coverage": abl["fact_coverage"],
            "gate": abl["gate"],
            "ground_truth_audit": abl["ground_truth_audit"],
            "injection_checklist": abl_inj["checklist"],
            "injection_per_rule_fpr": {
                k: v["false_positive_rate"] for k, v in abl_inj["per_rule"].items()
            },
        }
    return out


def evaluate(n: int = 200) -> dict[str, Any]:
    ruleset = load_ruleset()
    return {
        "generated_by": "python -m evals.run",
        "data": "synthetic (seeded simulator); no real patient data",
        "ruleset_version": ruleset.version,
        "generator": TemplateSOAPGenerator.name,
        "self_review_baseline": SimulatedSelfReviewer.name,
        "aci_fixture": eval_aci_fixture(TemplateSOAPGenerator(seed=DEV_SEED)),
        "dev": evaluate_seed(DEV_SEED, n, ablation=True),
        "holdout": evaluate_seed(HOLDOUT_SEED, n, ablation=False),
    }


def run_live(n: int, model: str) -> dict[str, Any]:  # pragma: no cover - needs network + key
    from clinical_soap_summarizer.generate import AnthropicSOAPGenerator
    from evals.self_review import LLMSelfReviewer

    encounters = simulate(n, DEV_SEED)
    engine = ChecklistEngine()
    gen = eval_generation(
        encounters, AnthropicSOAPGenerator(model=model), engine, default_extractor()
    )
    items = build_benchmark(simulate(200, DEV_SEED), 300, 100, INJECTION_SEED)[: 4 * n]
    by_id = {e.encounter_id: e for e in simulate(200, DEV_SEED)}
    reviewer = LLMSelfReviewer(model=model)
    hits: Counter[str] = Counter()
    tot: Counter[str] = Counter()
    for item in items:
        tot[item.corruption] += 1
        if reviewer.review(by_id[item.encounter_id].transcript, item.note).raised:
            hits[item.corruption] += 1
    return {
        "model": model,
        "generation": gen,
        "llm_self_review": {c: _ratio(hits[c], tot[c]) for c in sorted(tot)},
    }


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--n", type=int, default=200)
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    parser.add_argument(
        "--check", action="store_true", help="fail if results differ from committed"
    )
    parser.add_argument("--live", type=int, default=0, help="also run the live API on N encounters")
    args = parser.parse_args(argv)

    metrics = evaluate(args.n)
    text = json.dumps(metrics, indent=2, sort_keys=True) + "\n"
    if args.check:
        committed = (args.out / "metrics.json").read_text(encoding="utf-8")
        if committed != text:
            print("evaluation results differ from evals/results/metrics.json", file=sys.stderr)
            raise SystemExit(1)
        print("evaluation results match the committed metrics")
        return
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "metrics.json").write_text(text, encoding="utf-8", newline="\n")
    (args.out / "report.md").write_text(render_report(metrics), encoding="utf-8", newline="\n")
    print(f"wrote {args.out / 'metrics.json'} and {args.out / 'report.md'}")
    dev = metrics["dev"]
    print(
        "dev: fact coverage {:.1%}, expected-rule recall {:.1%}, clean specificity {:.1%}".format(
            dev["generation"]["fact_coverage"]["overall"]["rate"],
            dev["injection"]["checklist"]["expected_rule_recall"]["rate"],
            dev["injection"]["checklist"]["specificity_clean_pass"]["rate"],
        )
    )
    if args.live:
        settings = get_settings()
        if not settings.live_llm_available:
            print("--live requested but ANTHROPIC_API_KEY is not set; skipping")
            return
        live = run_live(args.live, settings.anthropic_model)
        live_path = args.out / "live_metrics.json"
        live_path.write_text(json.dumps(live, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {live_path} (live API results; not committed by default)")


if __name__ == "__main__":
    main()
