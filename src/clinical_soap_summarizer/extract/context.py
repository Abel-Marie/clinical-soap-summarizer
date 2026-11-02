"""A pure-Python implementation of the ConText algorithm (Harkema et al., 2009).

ConText decides, for a target concept in a sentence, whether it is negated, uncertain,
hypothetical, historical, or experienced by someone other than the patient. It does this with
trigger phrases that open a scope (forward or backward), pseudo-triggers that look like triggers
but are not ("no increase"), and terminators ("but", "however") that close a scope.

This replaces medSpaCy's ConText component so the project runs without spaCy model downloads.
It follows the same trigger / scope / terminator design but is a reimplementation, not a port.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from clinical_soap_summarizer.extract.lexicon import TRIGGERS

_TOKEN = re.compile(r"[a-z0-9µ]+(?:['’][a-z]+)?|[^\sa-z0-9]")


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class TriggerHit:
    phrase: str
    category: str
    direction: str
    start: int  # token index, inclusive
    end: int  # token index, exclusive


@dataclass(frozen=True)
class Modifiers:
    negated: bool = False
    uncertain: bool = False
    hypothetical: bool = False
    historical: bool = False
    family: bool = False
    triggers: tuple[str, ...] = field(default=(), compare=False)


def tokenize(text: str) -> list[Token]:
    return [Token(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(text.lower())]


class ConText:
    def __init__(
        self,
        triggers: tuple[tuple[str, str, str], ...] = TRIGGERS,
        max_forward: int = 20,
        max_backward: int = 6,
    ) -> None:
        compiled = [(tuple(t.text for t in tokenize(p)), p, c, d) for p, c, d in triggers]
        # longest phrase first so "no evidence of" beats "no"
        self._triggers = sorted(compiled, key=lambda x: len(x[0]), reverse=True)
        self.max_forward = max_forward
        self.max_backward = max_backward

    def find_triggers(self, tokens: list[Token]) -> list[TriggerHit]:
        words = [t.text for t in tokens]
        hits: list[TriggerHit] = []
        i = 0
        while i < len(words):
            for seq, phrase, category, direction in self._triggers:
                if tuple(words[i : i + len(seq)]) == seq:
                    hits.append(TriggerHit(phrase, category, direction, i, i + len(seq)))
                    i += len(seq)
                    break
            else:
                i += 1
        return hits

    def modifiers(
        self, tokens: list[Token], hits: list[TriggerHit], target_start: int, target_end: int
    ) -> Modifiers:
        """Modifiers for the target occupying token indices [target_start, target_end)."""
        terminators = [h for h in hits if h.category == "TERMINATE"]
        found: dict[str, bool] = {}
        used: list[str] = []
        for h in hits:
            if h.category in {"TERMINATE", "PSEUDO"}:
                continue
            if h.start < target_end and target_start < h.end:  # overlaps the target itself
                continue
            if h.direction == "forward" and h.end <= target_start:
                if target_start - h.end > self.max_forward:
                    continue
                if any(h.end <= t.start and t.end <= target_start for t in terminators):
                    continue
            elif h.direction == "backward" and h.start >= target_end:
                if h.start - target_end > self.max_backward:
                    continue
                if any(target_end <= t.start and t.end <= h.start for t in terminators):
                    continue
            else:
                continue
            found[h.category] = True
            used.append(h.phrase)
        return Modifiers(
            negated=found.get("NEGATED", False),
            uncertain=found.get("UNCERTAIN", False),
            hypothetical=found.get("HYPOTHETICAL", False),
            historical=found.get("HISTORICAL", False),
            family=found.get("FAMILY", False),
            triggers=tuple(used),
        )


def char_to_token_span(tokens: list[Token], start: int, end: int) -> tuple[int, int]:
    """Map a character span to the token-index span that covers it."""
    first = next((i for i, t in enumerate(tokens) if t.end > start), len(tokens))
    last = next((i for i in range(len(tokens) - 1, -1, -1) if tokens[i].start < end), first)
    return first, max(last + 1, first + 1)
