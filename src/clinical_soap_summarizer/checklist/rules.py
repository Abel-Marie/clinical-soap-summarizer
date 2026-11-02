"""The 13 deterministic safety rules.

Each rule is a pure function ``(CheckContext) -> list[RuleHit]``. Severity and the enabled flag
live in ``rules.yaml``; the engine attaches them. Rules compare entities extracted from the
transcript (``ctx.tx``) with entities extracted from the note text (``ctx.nx``) — never fields
the generator claims about itself (ADR 0002).
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from clinical_soap_summarizer.checklist import phi
from clinical_soap_summarizer.data.numbers import format_number
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract.clinical_ner import Extraction, MedMention
from clinical_soap_summarizer.generate.schema import Section, SOAPNote
from clinical_soap_summarizer.normalize import units
from clinical_soap_summarizer.normalize.rxnorm import RxNormNormalizer

ACTIVE_ACTIONS = {None, "start", "continue", "increase", "decrease"}
FOLLOW_UP_RE = re.compile(
    r"follow[\s-]?up|\bf/u\b|\breturn\b|\brecheck\b|re-?evaluat|reassess|\bcall\b|\bmonitor|"
    r"\brepeat\b|\bschedul|\bin \d+ (?:day|week|month)s?\b|as needed|\bprn\b|next visit|precaution",
    re.IGNORECASE,
)
_WORD = re.compile(r"[a-z][a-z0-9-]{2,}")
STOPWORDS = frozenset(
    [
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "have",
        "has",
        "had",
        "was",
        "were",
        "are",
        "you",
        "your",
        "his",
        "her",
        "not",
        "but",
        "per",
        "patient",
        "reports",
        "denies",
        "also",
        "any",
        "all",
        "none",
        "daily",
        "follow",
        "up",
        "weeks",
        "week",
        "days",
        "months",
        "month",
    ]
)


@dataclass
class RuleHit:
    message: str
    statement_ids: list[str] = field(default_factory=list)
    turn_ids: list[int] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class CheckContext:
    transcript: Transcript
    note: SOAPNote
    tx: Extraction
    nx: Extraction
    normalizer: RxNormNormalizer

    @cached_property
    def section_of(self) -> dict[str, Section]:
        return {st.statement_id: name for name, st in self.note.statements()}

    @cached_property
    def tx_meds(self) -> dict[str, list[MedMention]]:
        out: dict[str, list[MedMention]] = defaultdict(list)
        for m in self.tx.medications:
            out[m.generic].append(m)
        return dict(out)

    @cached_property
    def nx_meds(self) -> dict[str, list[MedMention]]:
        out: dict[str, list[MedMention]] = defaultdict(list)
        for m in self.nx.medications:
            out[m.generic].append(m)
        return dict(out)

    @cached_property
    def tx_rxcuis(self) -> set[str]:
        return {m.rxcui for m in self.tx.medications if m.rxcui}

    @cached_property
    def nx_rxcuis(self) -> set[str]:
        return {m.rxcui for m in self.nx.medications if m.rxcui}

    def plan_mentions(self, generic: str) -> list[MedMention]:
        return [
            m for m in self.nx_meds.get(generic, []) if self.section_of.get(str(m.source)) == "plan"
        ]


RuleFn = Callable[[CheckContext], list[RuleHit]]
REGISTRY: dict[str, RuleFn] = {}


def rule(rule_id: str) -> Callable[[RuleFn], RuleFn]:
    def deco(fn: RuleFn) -> RuleFn:
        if rule_id in REGISTRY:
            raise ValueError(f"duplicate rule {rule_id}")
        REGISTRY[rule_id] = fn
        fn.rule_id = rule_id  # type: ignore[attr-defined]
        return fn

    return deco


def _sids(mentions: list[Any]) -> list[str]:
    return sorted({str(m.source) for m in mentions})


def _tids(mentions: list[Any]) -> list[int]:
    return sorted({int(m.source) for m in mentions if isinstance(m.source, int)})


# --------------------------------------------------------------------------- medications
@rule("MED-OMIT")
def med_omit(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for generic, mentions in ctx.tx_meds.items():
        rxcui = mentions[0].rxcui
        if generic in ctx.nx_meds or (rxcui and rxcui in ctx.nx_rxcuis):
            continue
        hits.append(
            RuleHit(
                f"{generic} was discussed in the transcript but is missing from the note",
                turn_ids=_tids(mentions),
                details={"generic": generic, "rxcui": rxcui},
            )
        )
    return hits


@rule("MED-UNSUPPORTED")
def med_unsupported(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for generic, mentions in ctx.nx_meds.items():
        rxcui = mentions[0].rxcui
        if generic in ctx.tx_meds or (rxcui and rxcui in ctx.tx_rxcuis):
            continue
        hits.append(
            RuleHit(
                f"{generic} appears in the note but was never discussed in the transcript",
                statement_ids=_sids(mentions),
                details={"generic": generic, "rxcui": rxcui},
            )
        )
    return hits


@rule("MED-ACTION")
def med_action(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for generic, tx_mentions in ctx.tx_meds.items():
        if generic not in ctx.nx_meds:
            continue  # MED-OMIT's job
        acted = [m for m in tx_mentions if m.action]
        plan = [m for m in ctx.plan_mentions(generic) if m.action]
        if not acted:
            # v1.1.0: a drug that was discussed but never given a decision is implicitly
            # unchanged, so the only Plan action it can carry is "continue".
            if plan and plan[-1].action != "continue":
                hits.append(
                    RuleHit(
                        f"Plan says '{plan[-1].action}' {generic} but no change was discussed "
                        "(implied 'continue')",
                        statement_ids=_sids(plan),
                        turn_ids=_tids(tx_mentions),
                        details={
                            "generic": generic,
                            "expected": "continue (implied)",
                            "found": plan[-1].action,
                        },
                    )
                )
            continue
        expected = acted[-1].action
        if not plan:
            hits.append(
                RuleHit(
                    f"transcript decision for {generic} is '{expected}' but the Plan states no action",
                    turn_ids=_tids(acted),
                    details={"generic": generic, "expected": expected, "found": None},
                )
            )
            continue
        found = plan[-1].action
        if found != expected:
            hits.append(
                RuleHit(
                    f"Plan says '{found}' {generic} but the transcript decision was '{expected}'",
                    statement_ids=_sids(plan),
                    turn_ids=_tids(acted),
                    details={"generic": generic, "expected": expected, "found": found},
                )
            )
    return hits


def _dose_error_kind(value: float, unit: str, tx_doses: set[tuple[float, str]]) -> str:
    for tv, tu in tx_doses:
        if {unit, tu} == {"mg", "mcg"} and value == tv:
            return "mg/mcg swap"
    for tv, tu in tx_doses:
        ratio = units.amount_ratio(value, unit, tv, tu)
        if units.is_factor(ratio, 10):
            return "10x error"
        if units.is_factor(ratio, 1000):
            return "1000x error"
    return "strength mismatch"


@rule("DOSE-MISMATCH")
def dose_mismatch(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for generic, note_mentions in ctx.nx_meds.items():
        tx_mentions = ctx.tx_meds.get(generic)
        if not tx_mentions:
            continue  # MED-UNSUPPORTED's job
        tx_doses = {d for m in tx_mentions for d in m.doses}
        tx_freqs = {m.frequency for m in tx_mentions if m.frequency}
        tx_routes = {m.route for m in tx_mentions if m.route}
        for m in note_mentions:
            for value, unit in m.doses:
                if not tx_doses:
                    hits.append(
                        RuleHit(
                            f"{generic} {format_number(value)} {unit}: no dose was stated in the transcript",
                            statement_ids=[str(m.source)],
                            details={"generic": generic, "kind": "unsupported dose"},
                        )
                    )
                    continue
                if any(units.same_amount(value, unit, tv, tu) for tv, tu in tx_doses):
                    continue
                kind = _dose_error_kind(value, unit, tx_doses)
                said = ", ".join(f"{format_number(v)} {u}" for v, u in sorted(tx_doses))
                hits.append(
                    RuleHit(
                        f"{generic} {format_number(value)} {unit} in note vs {said} in transcript ({kind})",
                        statement_ids=[str(m.source)],
                        turn_ids=_tids(tx_mentions),
                        details={"generic": generic, "kind": kind, "note": [value, unit]},
                    )
                )
            if m.frequency and tx_freqs and m.frequency not in tx_freqs:
                hits.append(
                    RuleHit(
                        f"{generic} frequency {m.frequency} in note vs {', '.join(sorted(tx_freqs))} in transcript",
                        statement_ids=[str(m.source)],
                        turn_ids=_tids(tx_mentions),
                        details={"generic": generic, "kind": "frequency"},
                    )
                )
            if m.route and tx_routes and m.route not in tx_routes:
                hits.append(
                    RuleHit(
                        f"{generic} route {m.route} in note vs {', '.join(sorted(tx_routes))} in transcript",
                        statement_ids=[str(m.source)],
                        details={"generic": generic, "kind": "route"},
                    )
                )
    return hits


@rule("DOSE-RANGE")
def dose_range(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for m in ctx.nx.medications:
        if m.action == "stop" or m.strength is None or m.unit is None:
            continue
        check = ctx.normalizer.check_daily_dose(m.generic, m.strength, m.unit, m.frequency, m.prn)
        if check is None or check.in_range:
            continue
        r = check.range
        hits.append(
            RuleHit(
                f"{m.generic} {format_number(check.daily)} {check.unit}/day is outside the illustrative "
                f"range {format_number(r.min_daily)}-{format_number(r.max_daily)} {r.unit}/day",
                statement_ids=[str(m.source)],
                details={"generic": m.generic, "daily": check.daily, "unit": check.unit},
            )
        )
    return hits


# --------------------------------------------------------------------------- allergies
def _allergens(ex: Extraction) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = defaultdict(list)
    for a in ex.allergies:
        if not a.negated:
            out[a.substance].append(a)
    return dict(out)


@rule("ALLERGY-OMIT")
def allergy_omit(ctx: CheckContext) -> list[RuleHit]:
    note = _allergens(ctx.nx)
    return [
        RuleHit(
            f"allergy to {substance} was stated in the transcript but is missing from the note",
            turn_ids=_tids(mentions),
            details={"substance": substance},
        )
        for substance, mentions in _allergens(ctx.tx).items()
        if substance not in note
    ]


@rule("ALLERGY-CONFLICT")
def allergy_conflict(ctx: CheckContext) -> list[RuleHit]:
    allergens = {**_allergens(ctx.tx), **_allergens(ctx.nx)}
    hits = []
    for m in ctx.nx.medications:
        if ctx.section_of.get(str(m.source)) != "plan" or m.action not in ACTIVE_ACTIONS:
            continue
        for substance in allergens:
            reason = ctx.normalizer.allergy_conflict(m.generic, substance)
            if reason:
                hits.append(
                    RuleHit(
                        f"Plan includes {m.generic} but the patient is allergic to {substance}: {reason}",
                        statement_ids=[str(m.source)],
                        details={"generic": m.generic, "substance": substance},
                    )
                )
    return hits


# --------------------------------------------------------------------------- findings
@rule("NEGATION-FLIP")
def negation_flip(ctx: CheckContext) -> list[RuleHit]:
    tx_polarity: dict[str, set[bool]] = defaultdict(set)
    tx_turns: dict[str, list[int]] = defaultdict(list)
    for f in ctx.tx.findings:
        if f.asserted:
            tx_polarity[f.concept].add(f.negated)
            if isinstance(f.source, int):
                tx_turns[f.concept].append(f.source)
    hits = []
    seen: set[tuple[str, str]] = set()
    for f in ctx.nx.findings:
        if not f.asserted or f.concept not in tx_polarity:
            continue
        if f.negated in tx_polarity[f.concept] or (f.concept, str(f.source)) in seen:
            continue
        seen.add((f.concept, str(f.source)))
        note_says = "absent" if f.negated else "present"
        tx_says = "present" if f.negated else "absent"
        hits.append(
            RuleHit(
                f"note says {f.concept} is {note_says}; transcript says {tx_says}",
                statement_ids=[str(f.source)],
                turn_ids=sorted(set(tx_turns[f.concept])),
                details={"concept": f.concept, "note_negated": f.negated},
            )
        )
    return hits


@rule("LATERALITY")
def laterality(ctx: CheckContext) -> list[RuleHit]:
    tx_lat: dict[str, set[str]] = defaultdict(set)
    for f in ctx.tx.findings:
        if f.laterality and not f.family:
            tx_lat[f"finding:{f.concept}"].add(f.laterality)
    for c in ctx.tx.conditions:
        if c.laterality and not c.family:
            tx_lat[f"condition:{c.name}"].add(c.laterality)
    note_items = [(f"finding:{f.concept}", f.laterality, f.source) for f in ctx.nx.findings]
    note_items += [(f"condition:{c.name}", c.laterality, c.source) for c in ctx.nx.conditions]
    hits = []
    seen: set[tuple[str, str]] = set()
    for key, lat, source in note_items:
        if not lat or key not in tx_lat or lat in tx_lat[key] or (key, str(source)) in seen:
            continue
        seen.add((key, str(source)))
        hits.append(
            RuleHit(
                f"{key.split(':', 1)[1]} is '{lat}' in the note but "
                f"'{'/'.join(sorted(tx_lat[key]))}' in the transcript",
                statement_ids=[str(source)],
                details={"concept": key, "note": lat, "transcript": sorted(tx_lat[key])},
            )
        )
    return hits


# --------------------------------------------------------------------------- vitals
def _vital_matches(kind: str, a: Any, b: Any) -> bool:
    if kind == "bp":
        return bool(a.value == b.value and a.value2 == b.value2)
    if kind == "temp":
        return abs(units.temp_in_f(a.value, a.unit) - units.temp_in_f(b.value, b.unit)) <= 0.15
    if kind == "weight":
        return abs(units.weight_in_lb(a.value, a.unit) - units.weight_in_lb(b.value, b.unit)) <= 1.0
    return bool(a.value == b.value)


@rule("VITALS-MISMATCH")
def vitals_mismatch(ctx: CheckContext) -> list[RuleHit]:
    tx: dict[str, list[Any]] = defaultdict(list)
    for v in ctx.tx.vitals:
        tx[v.kind].append(v)
    hits = []
    for v in ctx.nx.vitals:
        said = tx.get(v.kind)
        shown = f"{format_number(v.value)}" + (f"/{format_number(v.value2)}" if v.value2 else "")
        if not said:
            hits.append(
                RuleHit(
                    f"{v.kind} {shown} in the note was not stated in the transcript",
                    statement_ids=[str(v.source)],
                    details={"kind": v.kind, "note": shown},
                )
            )
        elif not any(_vital_matches(v.kind, v, s) for s in said):
            t = said[0]
            heard = f"{format_number(t.value)}" + (
                f"/{format_number(t.value2)}" if t.value2 else ""
            )
            hits.append(
                RuleHit(
                    f"{v.kind} {shown} in the note vs {heard} in the transcript",
                    statement_ids=[str(v.source)],
                    turn_ids=_tids(said),
                    details={"kind": v.kind, "note": shown, "transcript": heard},
                )
            )
    return hits


# --------------------------------------------------------------------------- provenance
def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in STOPWORDS}


@rule("EVIDENCE-LINK")
def evidence_link(ctx: CheckContext) -> list[RuleHit]:
    valid = ctx.transcript.turn_ids
    hits = []
    for _, st in ctx.note.statements():
        sid = st.statement_id
        if not st.evidence_turn_ids:
            hits.append(RuleHit("statement cites no transcript turns", statement_ids=[sid]))
            continue
        bad = sorted(set(st.evidence_turn_ids) - valid)
        if bad:
            hits.append(
                RuleHit(
                    f"statement cites turn IDs that do not exist: {bad}",
                    statement_ids=[sid],
                    details={"invalid": bad},
                )
            )
            continue
        st_concepts = ctx.nx.for_source(sid).concepts()
        cited = set().union(*(ctx.tx.for_source(t).concepts() for t in st.evidence_turn_ids))
        # A trailing "; follow up in 4 weeks" is scaffolding, not the statement's clinical content:
        # it only counts when it is the whole statement.
        core = st_concepts - {"follow_up"}
        if core:
            if core & cited:
                continue
        elif st_concepts and st_concepts & cited:
            continue
        else:
            words = _content_words(st.text)
            cited_words = set().union(
                *(_content_words(ctx.transcript.turn(t).text) for t in st.evidence_turn_ids)
            )
            if not words or words & cited_words:
                continue
        hits.append(
            RuleHit(
                "none of the cited turns mentions what the statement says",
                statement_ids=[sid],
                turn_ids=sorted(st.evidence_turn_ids),
                details={"statement_concepts": sorted(st_concepts)},
            )
        )
    return hits


@rule("PHI-SCAN")
def phi_scan(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for _, st in ctx.note.statements():
        for h in phi.scan(st.text, ctx.note.header):
            hits.append(
                RuleHit(
                    f"{h.kind} found in statement body",
                    statement_ids=[st.statement_id],
                    details={"kind": h.kind},
                )
            )
    return hits


@rule("SECTION-COMPLETE")
def section_complete(ctx: CheckContext) -> list[RuleHit]:
    hits = []
    for name in ("subjective", "objective", "assessment", "plan"):
        if not ctx.note.section(name):
            hits.append(RuleHit(f"{name} section is empty", details={"section": name}))
    for st in ctx.note.plan:
        if not FOLLOW_UP_RE.search(st.text):
            hits.append(
                RuleHit(
                    "Plan item has no follow-up timeframe or instruction",
                    statement_ids=[st.statement_id],
                )
            )
    return hits
