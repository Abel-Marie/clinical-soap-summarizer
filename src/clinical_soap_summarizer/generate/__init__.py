"""SOAP note schema, the offline template generator, the live Anthropic generator, and the gold
reference renderer."""

from clinical_soap_summarizer.generate.reference import header_for, render_reference
from clinical_soap_summarizer.generate.schema import NoteHeader, Section, SOAPNote, Statement
from clinical_soap_summarizer.generate.soap_generator import (
    AnthropicSOAPGenerator,
    OmissionRates,
    SOAPGenerator,
    TemplateSOAPGenerator,
    get_generator,
)

__all__ = [
    "AnthropicSOAPGenerator",
    "NoteHeader",
    "OmissionRates",
    "SOAPGenerator",
    "SOAPNote",
    "Section",
    "Statement",
    "TemplateSOAPGenerator",
    "get_generator",
    "header_for",
    "render_reference",
]
