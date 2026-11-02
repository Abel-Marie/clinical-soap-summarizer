"""Deterministic loaders for ACI-Bench- and MTS-Dialog-format CSV files, plus JSONL I/O for
simulated encounters.

The repository ships small *hand-written synthetic* fixtures in both layouts
(``data/fixtures/``). The real datasets can be placed next to them and read with the same
functions; nothing in the build downloads them.

ACI-Bench layout: columns ``dataset, encounter_id, dialogue, note``; the dialogue is one string
with lines like ``[doctor] ...`` / ``[patient] ...``.

MTS-Dialog layout: columns ``ID, section_header, section_text, dialogue``; the dialogue is one
string with lines like ``Doctor: ...`` / ``Patient: ...``.
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Iterable
from pathlib import Path

from pydantic import BaseModel

from clinical_soap_summarizer.data.schema import Encounter, Speaker, Transcript, Turn

_ACI_LINE = re.compile(r"^\s*\[(?P<speaker>[a-z_]+)\]\s*(?P<text>.*)$", re.IGNORECASE)
_MTS_LINE = re.compile(r"^\s*(?P<speaker>[A-Za-z_]+)\s*:\s*(?P<text>.*)$")


class ExternalSample(BaseModel):
    """A transcript from an external-format file together with its reference note text."""

    transcript: Transcript
    reference_note: str
    section_header: str | None = None


def _speaker(label: str) -> Speaker:
    return "doctor" if label.lower().startswith("doctor") else "patient"


def parse_dialogue(encounter_id: str, dialogue: str, source: str) -> Transcript:
    """Split a dialogue string into numbered turns. Continuation lines without a speaker tag are
    appended to the previous turn."""
    pattern = _ACI_LINE if source == "aci-bench" else _MTS_LINE
    turns: list[Turn] = []
    for raw in dialogue.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        match = pattern.match(line)
        if match:
            turns.append(
                Turn(
                    turn_id=len(turns) + 1,
                    speaker=_speaker(match.group("speaker")),
                    text=match.group("text").strip(),
                )
            )
        elif turns:
            turns[-1] = turns[-1].model_copy(update={"text": f"{turns[-1].text} {line}"})
    return Transcript(encounter_id=encounter_id, source=source, turns=turns)


def load_aci_bench(path: Path) -> list[ExternalSample]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [
        ExternalSample(
            transcript=parse_dialogue(row["encounter_id"], row["dialogue"], "aci-bench"),
            reference_note=row["note"],
        )
        for row in rows
    ]


def load_mts_dialog(path: Path) -> list[ExternalSample]:
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [
        ExternalSample(
            transcript=parse_dialogue(f"MTS-{row['ID']}", row["dialogue"], "mts-dialog"),
            reference_note=row["section_text"],
            section_header=row["section_header"],
        )
        for row in rows
    ]


def save_encounters(encounters: Iterable[Encounter], path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for enc in encounters:
            fh.write(enc.model_dump_json() + "\n")
            n += 1
    return n


def load_encounters(path: Path) -> list[Encounter]:
    with path.open(encoding="utf-8") as fh:
        return [Encounter.model_validate(json.loads(line)) for line in fh if line.strip()]
