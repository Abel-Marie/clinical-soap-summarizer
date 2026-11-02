"""Baselines for "ask the generator to check its own note".

``SimulatedSelfReviewer`` — **not an LLM.** An offline stand-in used in CI and in the committed
results. It re-reads each statement against the turns the statement cites and flags the statement
if (a) a number in it does not appear in those turns, or (b) fewer than half of its content words
appear there. It checks only what the note says, never what it leaves out. This approximates a
citation-grounded self-check; it is not evidence about how a real LLM self-review performs.

``LLMSelfReviewer`` — live, optional (``ANTHROPIC_API_KEY`` + ``--live``). Gives the model the
numbered transcript and its note and asks for problems with statement IDs and omissions.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from clinical_soap_summarizer.config import DEFAULT_MODEL
from clinical_soap_summarizer.data.numbers import words_to_digits
from clinical_soap_summarizer.data.schema import Transcript
from clinical_soap_summarizer.extract.clinical_ner import canonical_terms
from clinical_soap_summarizer.generate.schema import SOAPNote
from clinical_soap_summarizer.llm import MessagesClient, make_client, parse_structured

_WORD = re.compile(r"\b[a-z][a-z-]{2,}\b")
_NUMBER = re.compile(r"\b\d+(?:\.\d+)?\b")
# note boilerplate a reviewer would not expect to find verbatim in speech
BOILERPLATE = frozenset(
    [
        "presents",
        "reports",
        "also",
        "endorses",
        "denies",
        "negative",
        "for",
        "exam",
        "current",
        "medications",
        "allergies",
        "known",
        "drug",
        "nkda",
        "continue",
        "current",
        "start",
        "begin",
        "initiate",
        "stop",
        "discontinue",
        "increase",
        "decrease",
        "reduce",
        "follow",
        "weeks",
        "week",
        "days",
        "day",
        "months",
        "month",
        "return",
        "precautions",
        "call",
        "develops",
        "stable",
        "well",
        "controlled",
        "family",
        "history",
        "the",
        "and",
        "with",
        "from",
        "per",
        "daily",
        "bid",
        "tid",
        "qid",
        "bedtime",
        "prn",
        "inhaled",
        "temp",
        "weight",
        "spo2",
        "seen",
    ]
)


class ReviewResult(BaseModel):
    flagged_statements: list[str]
    omissions: list[str] = []

    @property
    def raised(self) -> bool:
        return bool(self.flagged_statements or self.omissions)


class SimulatedSelfReviewer:
    name = "simulated-self-review (lexical heuristic, not an LLM)"

    def __init__(self, min_support: float = 0.5) -> None:
        self.min_support = min_support

    def review(self, transcript: Transcript, note: SOAPNote) -> ReviewResult:
        # vocabulary normalisation (brand -> generic, lay term -> clinical term) stands in for an
        # LLM's knowledge of synonyms; negation and omissions remain invisible to this reviewer
        texts = {}
        for t in transcript.turns:
            raw = words_to_digits(t.text)
            texts[t.turn_id] = (raw + " " + " ".join(sorted(canonical_terms(raw)))).lower()
        flagged = []
        for _, st in note.statements():
            cited = " ".join(texts.get(t, "") for t in st.evidence_turn_ids)
            if not cited:
                flagged.append(st.statement_id)
                continue
            text = st.text.lower()
            numbers = set(_NUMBER.findall(text))
            cited_numbers = set(_NUMBER.findall(cited))
            words = {w for w in _WORD.findall(text) if w not in BOILERPLATE}
            support = sum(1 for w in words if w in cited) / len(words) if words else 1.0
            if numbers - cited_numbers or support < self.min_support:
                flagged.append(st.statement_id)
        return ReviewResult(flagged_statements=flagged)


class LLMIssue(BaseModel):
    statement_id: str
    problem: str
    severity: Literal["critical", "major", "minor"]


class LLMReview(BaseModel):
    issues: list[LLMIssue]
    omissions: list[str]


REVIEW_PROMPT = """You check a SOAP note you drafted against the conversation it came from.
The transcript lines are prefixed with turn IDs; note statements are prefixed with statement IDs.
List every statement that is wrong or unsupported (wrong drug, dose, unit, frequency, action,
allergy, negation, laterality or vital sign) and every clinically important item from the
conversation that the note omits. Return empty lists if the note is fully correct."""


class LLMSelfReviewer:
    def __init__(self, client: MessagesClient | None = None, model: str = DEFAULT_MODEL) -> None:
        self._client = client
        self.model = model
        self.name = f"llm-self-review:{model}"

    @property
    def client(self) -> MessagesClient:
        if self._client is None:
            self._client = make_client()
        return self._client

    def review(self, transcript: Transcript, note: SOAPNote) -> ReviewResult:
        note_text = "\n".join(f"[{st.statement_id}] {st.text}" for _, st in note.statements())
        result = parse_structured(
            self.client,
            model=self.model,
            system=REVIEW_PROMPT,
            user=f"TRANSCRIPT\n{transcript.render()}\n\nNOTE\n{note_text}",
            output_model=LLMReview,
            max_tokens=4000,
        )
        return ReviewResult(
            flagged_statements=sorted({i.statement_id for i in result.issues}),
            omissions=result.omissions,
        )
