"""Checklist engine: loads the versioned rule set, runs enabled rules, and gates the note."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from clinical_soap_summarizer.checklist.rules import REGISTRY, CheckContext
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract.clinical_ner import (
    ClinicalExtractor,
    Extraction,
    default_extractor,
)
from clinical_soap_summarizer.generate.schema import SOAPNote
from clinical_soap_summarizer.normalize.rxnorm import RxNormNormalizer, default_normalizer

RULES_YAML = Path(__file__).with_name("rules.yaml")

Severity = Literal["critical", "major", "minor"]
GateStatus = Literal["PASS", "NEEDS_REVIEW", "BLOCKED"]
SEVERITY_ORDER: dict[str, int] = {"minor": 0, "major": 1, "critical": 2}


class RuleConfig(BaseModel):
    id: str
    severity: Severity
    enabled: bool = True
    description: str = ""


class RuleSet(BaseModel):
    ruleset: str
    version: str
    rules: list[RuleConfig]
    sha256: str

    def get(self, rule_id: str) -> RuleConfig:
        for r in self.rules:
            if r.id == rule_id:
                return r
        raise KeyError(rule_id)


class Flag(BaseModel):
    rule_id: str
    severity: Severity
    message: str
    statement_ids: list[str] = Field(default_factory=list)
    turn_ids: list[int] = Field(default_factory=list)
    details: dict[str, object] = Field(default_factory=dict)


class ChecklistReport(BaseModel):
    encounter_id: str
    note_hash: str
    generator: str
    ruleset_version: str
    ruleset_sha256: str
    rules_run: list[str]
    flags: list[Flag]
    status: GateStatus

    def counts(self) -> dict[str, int]:
        c = Counter(f.severity for f in self.flags)
        return {s: c.get(s, 0) for s in ("critical", "major", "minor")}

    def fired(self) -> set[str]:
        return {f.rule_id for f in self.flags}


class RuleSetError(ValueError):
    pass


def load_ruleset(path: Path = RULES_YAML) -> RuleSet:
    raw_bytes = path.read_bytes()
    raw = yaml.safe_load(raw_bytes)
    ruleset = RuleSet(
        ruleset=raw["ruleset"],
        version=str(raw["version"]),
        rules=[RuleConfig(**r) for r in raw["rules"]],
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
    )
    ids = [r.id for r in ruleset.rules]
    if len(ids) != len(set(ids)):
        raise RuleSetError("duplicate rule IDs in rules.yaml")
    unknown = set(ids) - set(REGISTRY)
    missing = set(REGISTRY) - set(ids)
    if unknown or missing:
        raise RuleSetError(
            f"rules.yaml and rules.py disagree: unknown={sorted(unknown)} missing={sorted(missing)}"
        )
    return ruleset


def gate_status(flags: list[Flag]) -> GateStatus:
    """critical -> BLOCKED, major -> NEEDS_REVIEW, otherwise PASS (ADR 0004)."""
    worst = max((SEVERITY_ORDER[f.severity] for f in flags), default=-1)
    if worst >= SEVERITY_ORDER["critical"]:
        return "BLOCKED"
    if worst >= SEVERITY_ORDER["major"]:
        return "NEEDS_REVIEW"
    return "PASS"


class ChecklistEngine:
    def __init__(
        self,
        ruleset: RuleSet | None = None,
        extractor: ClinicalExtractor | None = None,
        normalizer: RxNormNormalizer | None = None,
    ) -> None:
        self.ruleset = ruleset or load_ruleset()
        self.extractor = extractor or default_extractor()
        self.normalizer = normalizer or default_normalizer()
        self._tx_cache: dict[tuple[str, int], Extraction] = {}

    def _transcript_extraction(self, transcript: Transcript) -> Extraction:
        key = (transcript.encounter_id, hash(transcript.model_dump_json()))
        if key not in self._tx_cache:
            self._tx_cache[key] = self.extractor.extract_transcript(transcript)
        return self._tx_cache[key]

    def context(self, transcript: Transcript, note: SOAPNote) -> CheckContext:
        nx = self.extractor.extract_statements(
            (st.statement_id, st.text) for _, st in note.statements()
        )
        return CheckContext(
            transcript=transcript,
            note=note,
            tx=self._transcript_extraction(transcript),
            nx=nx,
            normalizer=self.normalizer,
        )

    def run(self, transcript: Transcript, note: SOAPNote) -> ChecklistReport:
        ctx = self.context(transcript, note)
        flags: list[Flag] = []
        rules_run: list[str] = []
        for cfg in self.ruleset.rules:
            if not cfg.enabled:
                continue
            rules_run.append(cfg.id)
            for hit in REGISTRY[cfg.id](ctx):
                flags.append(
                    Flag(
                        rule_id=cfg.id,
                        severity=cfg.severity,
                        message=hit.message,
                        statement_ids=hit.statement_ids,
                        turn_ids=hit.turn_ids,
                        details=hit.details,
                    )
                )
        return ChecklistReport(
            encounter_id=note.encounter_id,
            note_hash=note.content_hash(),
            generator=note.generator,
            ruleset_version=self.ruleset.version,
            ruleset_sha256=self.ruleset.sha256,
            rules_run=rules_run,
            flags=flags,
            status=gate_status(flags),
        )
