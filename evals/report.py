"""Render ``metrics.json`` as Markdown tables (``evals/results/report.md``)."""

from __future__ import annotations

from typing import Any

FACT_LABELS = {
    "medication_mentioned": "Medications (named)",
    "medication_correct": "Medications (action + dose + frequency correct)",
    "allergies": "Allergies / NKDA",
    "findings_present": "Findings reported present",
    "findings_negated": "Findings denied / absent",
    "vitals": "Vital signs",
    "conditions": "Assessment conditions",
    "family_history": "Family history",
    "follow_up": "Follow-up interval",
    "overall": "**Overall**",
}


def pct(x: dict[str, Any] | None) -> str:
    if not x or x.get("rate") is None:
        return "n/a"
    return f"{100 * x['rate']:.1f}% ({x['n']}/{x['of']})"


def _table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def generation_section(gen: dict[str, Any], title: str) -> str:
    rg = gen["rouge"]
    out = [f"### {title}", ""]
    out.append(
        _table(
            ["ROUGE-1 F1", "ROUGE-2 F1", "ROUGE-L F1", "Notes"],
            [
                [
                    f"{rg['rouge1_f1']:.3f}",
                    f"{rg['rouge2_f1']:.3f}",
                    f"{rg['rougeL_f1']:.3f}",
                    str(gen["n_notes"]),
                ]
            ],
        )
    )
    out += ["", "Entity recall (generated vs. reference note):", ""]
    out.append(_table(["Entity", "Recall"], [[k, pct(v)] for k, v in gen["entity_recall"].items()]))
    out += ["", "Fact coverage against simulator ground truth:", ""]
    out.append(
        _table(
            ["Fact type", "Covered"],
            [[FACT_LABELS.get(k, k), pct(v)] for k, v in gen["fact_coverage"].items()],
        )
    )
    audit = gen["ground_truth_audit"]
    c = audit["confusion"]
    out += ["", f"Gate on generated notes: {gen['gate']}", ""]
    out.append(
        _table(
            ["", "BLOCKED", "not BLOCKED"],
            [
                [
                    "Note has a critical error (ground truth)",
                    str(c["error_blocked"]),
                    str(c["error_not_blocked"]),
                ],
                [
                    "Note has no critical error",
                    str(c["clean_blocked"]),
                    str(c["clean_not_blocked"]),
                ],
            ],
        )
    )
    out += [
        "",
        f"Block recall {audit['block_recall']}, block precision {audit['block_precision']}; "
        f"error kinds: {audit['error_kinds']}",
        "",
    ]
    return "\n".join(out)


def injection_section(inj: dict[str, Any], title: str) -> str:
    out = [f"### {title}", ""]
    rows = []
    for c, v in inj["per_corruption"].items():
        rows.append(
            [
                c,
                f"`{v['expected_rule']}`",
                pct(v["expected_rule_fired"]),
                pct(v["gate_not_pass"]),
                pct(v["simulated_self_review"]),
            ]
        )
    out.append(
        _table(
            [
                "Corruption",
                "Target rule",
                "Target rule fired",
                "Gate not PASS",
                "Simulated self-review",
            ],
            rows,
        )
    )
    ck, sr = inj["checklist"], inj["simulated_self_review"]
    out += [
        "",
        _table(
            ["", "Deterministic checklist", "Simulated self-review"],
            [
                ["Corrupted notes detected", pct(ck["sensitivity_not_pass"]), pct(sr["detection"])],
                [
                    "Clean notes flagged (false alarms)",
                    pct(
                        {
                            **ck["specificity_clean_pass"],
                            "rate": 1 - ck["specificity_clean_pass"]["rate"],
                            "n": ck["specificity_clean_pass"]["of"]
                            - ck["specificity_clean_pass"]["n"],
                        }
                    ),
                    pct(sr["clean_flagged"]),
                ],
            ],
        ),
        "",
        f"Target-rule recall over all corruptions: {pct(ck['expected_rule_recall'])}. "
        f"Gate on corrupted notes: {ck['gate_corrupted']}; on clean notes: {ck['gate_clean']}.",
        "",
        "Per-rule recall (corruptions aimed at the rule) and false-positive rate (clean notes):",
        "",
    ]
    out.append(
        _table(
            ["Rule", "Recall", "False-positive rate"],
            [
                [f"`{k}`", pct(v["recall"]), pct(v["false_positive_rate"])]
                for k, v in inj["per_rule"].items()
            ],
        )
    )
    if inj["misses"]:
        out += ["", "Missed injections (target rule did not fire):", ""]
        out.append(
            _table(
                ["Note", "Corruption", "Edit", "Rules that fired"],
                [
                    [m["note_id"], m["corruption"], m["description"], m["fired"]]
                    for m in inj["misses"]
                ],
            )
        )
    out.append("")
    return "\n".join(out)


def render_report(m: dict[str, Any]) -> str:
    dev, hold = m["dev"], m["holdout"]
    aci = m["aci_fixture"]
    parts = [
        "# Evaluation report",
        "",
        "Generated by `python -m evals.run` (`make eval`). **All data is synthetic**; these numbers "
        "describe behaviour on the repository's seeded simulator, not on real clinical speech.",
        "",
        f"- Rule set: v{m['ruleset_version']}",
        f"- Generator: `{m['generator']}` (offline, deterministic)",
        f"- Baseline: {m['self_review_baseline']}",
        f"- Dev seed {dev['seed']}, held-out seed {hold['seed']}, {dev['n_encounters']} encounters each; "
        "injection benchmark 300 corrupted + 100 clean reference notes per seed",
        "",
        "## Generation (dev seed)",
        "",
        generation_section(dev["generation"], "Template generator vs. gold reference"),
        f"ACI-Bench-format fixture ({aci['n_notes']} hand-written synthetic notes): "
        f"ROUGE-1 {aci['rouge1_f1']:.3f}, ROUGE-2 {aci['rouge2_f1']:.3f}, ROUGE-L {aci['rougeL_f1']:.3f} "
        "(smoke test of the loader path, not a benchmark).",
        "",
        "## Error-injection benchmark (dev seed)",
        "",
        injection_section(dev["injection"], "Detection by corruption type"),
    ]
    if "ablation_no_dialogue_context" in dev:
        ab = dev["ablation_no_dialogue_context"]
        base = dev["generation"]
        parts += [
            "## Ablation: extractor without dialogue context (dev seed)",
            "",
            _table(
                ["Metric", "With dialogue context", "Without"],
                [
                    [
                        "Fact coverage (overall)",
                        pct(base["fact_coverage"]["overall"]),
                        pct(ab["fact_coverage"]["overall"]),
                    ],
                    [
                        "Denied findings covered",
                        pct(base["fact_coverage"]["findings_negated"]),
                        pct(ab["fact_coverage"]["findings_negated"]),
                    ],
                    [
                        "Allergies / NKDA covered",
                        pct(base["fact_coverage"]["allergies"]),
                        pct(ab["fact_coverage"]["allergies"]),
                    ],
                    [
                        "Generated notes BLOCKED",
                        str(base["gate"].get("BLOCKED", 0)),
                        str(ab["gate"].get("BLOCKED", 0)),
                    ],
                    [
                        "Clean reference notes passing",
                        pct(dev["injection"]["checklist"]["specificity_clean_pass"]),
                        pct(ab["injection_checklist"]["specificity_clean_pass"]),
                    ],
                ],
            ),
            "",
        ]
    parts += [
        "## Held-out seed",
        "",
        generation_section(hold["generation"], "Template generator vs. gold reference (held-out)"),
        injection_section(hold["injection"], "Detection by corruption type (held-out)"),
    ]
    return "\n".join(parts)
