"""Command-line entry point: ``python -m clinical_soap_summarizer.cli <stage>``.

Stages:
  data          simulate the synthetic encounters (data/synthetic/encounters.jsonl)
  run           generate a note per encounter, run the checklist, log every gate result
  verify-audit  verify the hash chain of the audit log
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from clinical_soap_summarizer.audit import AuditLog, record_gate, verify_chain
from clinical_soap_summarizer.checklist import ChecklistEngine
from clinical_soap_summarizer.config import Settings, get_settings
from clinical_soap_summarizer.data import Encounter, load_encounters, save_encounters, simulate
from clinical_soap_summarizer.generate import SOAPNote, TemplateSOAPGenerator, header_for
from clinical_soap_summarizer.generate.soap_generator import AnthropicSOAPGenerator
from clinical_soap_summarizer.llm import LLMRefusalError, LLMUnavailableError


def encounters_path(settings: Settings) -> Path:
    return settings.synthetic_dir / "encounters.jsonl"


def load_or_simulate(settings: Settings) -> list[Encounter]:
    path = encounters_path(settings)
    if path.exists():
        return load_encounters(path)
    return simulate(settings.n_encounters, settings.seed)


def stage_data(settings: Settings) -> None:
    encounters = simulate(settings.n_encounters, settings.seed)
    path = encounters_path(settings)
    n = save_encounters(encounters, path)
    n_turns = sum(len(e.transcript.turns) for e in encounters)
    n_facts = sum(len(e.all_fact_ids()) for e in encounters)
    print(f"wrote {n} synthetic encounters ({n_turns} turns, {n_facts} facts) to {path}")


def generate_note(settings: Settings, enc: Encounter, template: TemplateSOAPGenerator) -> SOAPNote:
    if settings.resolved_generator() == "anthropic":
        try:
            live = AnthropicSOAPGenerator(model=settings.anthropic_model)
            return live.generate(enc.transcript, header_for(enc))
        except (LLMUnavailableError, LLMRefusalError) as exc:
            print(f"{enc.encounter_id}: live generation unavailable ({exc}); using template")
    return template.generate(enc.transcript, header_for(enc))


def stage_run(settings: Settings) -> None:
    encounters = load_or_simulate(settings)
    template = TemplateSOAPGenerator(seed=settings.seed)
    engine = ChecklistEngine()
    log = AuditLog(settings.audit_log_path)
    settings.runs_dir.mkdir(parents=True, exist_ok=True)
    status: Counter[str] = Counter()
    with (
        (settings.runs_dir / "notes.jsonl").open("w", encoding="utf-8", newline="\n") as notes_fh,
        (settings.runs_dir / "reports.jsonl").open("w", encoding="utf-8", newline="\n") as rep_fh,
    ):
        for enc in encounters:
            note = generate_note(settings, enc, template)
            report = engine.run(enc.transcript, note)
            record_gate(log, report)
            notes_fh.write(note.model_dump_json() + "\n")
            rep_fh.write(report.model_dump_json() + "\n")
            status[report.status] += 1
    check = verify_chain(log.path)
    print(
        f"checked {len(encounters)} notes with rule set v{engine.ruleset.version}: "
        f"{json.dumps(dict(sorted(status.items())))}"
    )
    print(f"audit log {log.path}: {check.n_entries} entries, chain ok={check.ok}")


def stage_verify_audit(settings: Settings) -> None:
    result = verify_chain(settings.audit_log_path)
    print(result.model_dump_json(indent=2))
    if not result.ok:
        raise SystemExit(1)


STAGES = {"data": stage_data, "run": stage_run, "verify-audit": stage_verify_audit}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="css", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("stage", choices=sorted(STAGES))
    args = parser.parse_args(argv)
    STAGES[args.stage](get_settings())


if __name__ == "__main__":
    main()
