"""Command-line entry point: ``python -m clinical_soap_summarizer.cli <stage>``."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from clinical_soap_summarizer.config import Settings, get_settings
from clinical_soap_summarizer.data import save_encounters, simulate


def encounters_path(settings: Settings) -> Path:
    return settings.synthetic_dir / "encounters.jsonl"


def stage_data(settings: Settings) -> None:
    encounters = simulate(settings.n_encounters, settings.seed)
    path = encounters_path(settings)
    n = save_encounters(encounters, path)
    n_turns = sum(len(e.transcript.turns) for e in encounters)
    n_facts = sum(len(e.all_fact_ids()) for e in encounters)
    print(f"wrote {n} synthetic encounters ({n_turns} turns, {n_facts} facts) to {path}")


STAGES = {"data": stage_data}


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="css", description=__doc__)
    parser.add_argument("stage", choices=sorted(STAGES))
    args = parser.parse_args(argv)
    STAGES[args.stage](get_settings())


if __name__ == "__main__":
    main()
