from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from clinical_soap_summarizer.data import simulate
from clinical_soap_summarizer.data.schema import Encounter
from clinical_soap_summarizer.extract import default_extractor
from clinical_soap_summarizer.generate import (
    AnthropicSOAPGenerator,
    NoteHeader,
    OmissionRates,
    SOAPNote,
    TemplateSOAPGenerator,
    get_generator,
    header_for,
    render_reference,
)
from clinical_soap_summarizer.generate.soap_generator import DraftStatement, SOAPDraft


@pytest.fixture(scope="module")
def encounters() -> list[Encounter]:
    return simulate(40, seed=42)


def _valid_evidence(note: SOAPNote, enc: Encounter) -> bool:
    ids = enc.transcript.turn_ids
    return all(
        st.evidence_turn_ids and set(st.evidence_turn_ids) <= ids for _, st in note.statements()
    )


def test_from_sections_numbers_statements() -> None:
    note = SOAPNote.from_sections(
        "E1",
        {"subjective": [("Reports cough.", [2, 1, 2])], "plan": [("A.", [3]), ("B.", [4])]},
    )
    assert [st.statement_id for _, st in note.statements()] == ["S1", "P1", "P2"]
    assert note.subjective[0].evidence_turn_ids == [1, 2]
    assert note.statement("P2").text == "B."
    assert note.section_of("P1") == "plan"


def test_content_hash_changes_with_text() -> None:
    a = SOAPNote.from_sections("E1", {"subjective": [("Reports cough.", [1])]})
    b = SOAPNote.from_sections("E1", {"subjective": [("Denies cough.", [1])]})
    assert a.content_hash() != b.content_hash()
    assert a.content_hash() == a.model_copy(deep=True).content_hash()


def test_reference_note_covers_ground_truth(encounters: list[Encounter]) -> None:
    ex = default_extractor()
    for enc in encounters:
        note = render_reference(enc)
        assert _valid_evidence(note, enc), enc.encounter_id
        assert all(note.section(s) for s in ("subjective", "objective", "assessment", "plan"))
        note_meds = {m.generic for m in ex.extract_text(note.body_text(), 0).medications}
        assert {m.generic for m in enc.medications} <= note_meds
        assert note.header.mrn == enc.header.mrn
        assert enc.header.mrn not in note.body_text()


def test_template_generator_is_deterministic_and_grounded(encounters: list[Encounter]) -> None:
    gen = TemplateSOAPGenerator()
    for enc in encounters:
        a = gen.generate(enc.transcript, header_for(enc))
        b = gen.generate(enc.transcript, header_for(enc))
        assert a == b
        assert _valid_evidence(a, enc), enc.encounter_id
        assert a.generator == "template-v1"
        body = a.body_text()
        assert enc.header.phone not in body and enc.header.dob not in body


def test_template_generator_is_not_a_copy_of_the_reference(encounters: list[Encounter]) -> None:
    gen = TemplateSOAPGenerator()
    identical = sum(
        gen.generate(e.transcript).body_text() == render_reference(e).body_text()
        for e in encounters
    )
    assert identical < len(encounters) * 0.1


def test_omission_rates_drop_content(encounters: list[Encounter]) -> None:
    full = TemplateSOAPGenerator(omission=OmissionRates(0, 0, 0, 0, 0, 0))
    lossy = TemplateSOAPGenerator(omission=OmissionRates(1, 1, 1, 1, 1, 1))
    enc = encounters[0]
    assert len(lossy.generate(enc.transcript).statements()) < len(
        full.generate(enc.transcript).statements()
    )


class _FakeMessages:
    def __init__(self, draft: SOAPDraft) -> None:
        self.draft = draft
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(parsed_output=self.draft, stop_reason="end_turn")


def test_anthropic_generator_with_mocked_client(encounters: list[Encounter]) -> None:
    draft = SOAPDraft(
        subjective=[DraftStatement(text="Reports cough.", evidence_turn_ids=[2])],
        objective=[DraftStatement(text="HR 80.", evidence_turn_ids=[5])],
        assessment=[DraftStatement(text="Viral URI.", evidence_turn_ids=[7])],
        plan=[DraftStatement(text="Follow up in 1 week.", evidence_turn_ids=[9])],
    )
    fake = _FakeMessages(draft)
    gen = AnthropicSOAPGenerator(client=SimpleNamespace(messages=fake), model="claude-opus-5-5")
    enc = encounters[0]
    note = gen.generate(enc.transcript, NoteHeader(patient_name="X"))
    assert note.generator == "anthropic:claude-opus-5-5"
    assert [st.statement_id for _, st in note.statements()] == ["S1", "O1", "A1", "P1"]
    call = fake.calls[0]
    assert call["output_format"] is SOAPDraft
    assert "[1] DOCTOR:" in call["messages"][0]["content"]
    assert "evidence_turn_ids" in call["system"]


def test_draft_requires_evidence() -> None:
    with pytest.raises(ValueError):
        DraftStatement(text="x", evidence_turn_ids=[])


def test_get_generator() -> None:
    assert isinstance(get_generator("template"), TemplateSOAPGenerator)
    assert isinstance(get_generator("anthropic", model="claude-haiku-5-5"), AnthropicSOAPGenerator)
    with pytest.raises(ValueError):
        get_generator("nope")
