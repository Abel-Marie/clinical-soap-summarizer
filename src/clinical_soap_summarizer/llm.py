"""Thin wrapper around the optional Anthropic SDK.

The live path is never required: it is used only when ``ANTHROPIC_API_KEY`` is set and a caller
explicitly asks for it. Everything else (CI, tests, ``make eval``) runs offline. Tests inject a
fake client with the same ``messages.parse`` surface.
"""

from __future__ import annotations

import os
from typing import Any, Protocol

from pydantic import BaseModel


class LLMUnavailableError(RuntimeError):
    """Raised when the live path is requested but no key or SDK is available."""


class LLMRefusalError(RuntimeError):
    """Raised when the model declines the request (``stop_reason == "refusal"``)."""


class MessagesClient(Protocol):
    @property
    def messages(self) -> Any: ...


def make_client() -> MessagesClient:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise LLMUnavailableError("ANTHROPIC_API_KEY is not set; use the offline path instead")
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise LLMUnavailableError(
            "the `anthropic` package is not installed; run `uv sync --extra llm`"
        ) from exc
    return anthropic.Anthropic()


def parse_structured[M: BaseModel](
    client: MessagesClient,
    *,
    model: str,
    system: str,
    user: str,
    output_model: type[M],
    max_tokens: int = 16000,
) -> M:
    """Call ``messages.parse`` with a Pydantic output schema and return the validated object."""
    response = client.messages.parse(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=output_model,
    )
    if getattr(response, "stop_reason", None) == "refusal":
        raise LLMRefusalError(f"model {model} declined the request")
    parsed = getattr(response, "parsed_output", None)
    if parsed is None:
        raise LLMUnavailableError("model response did not contain a parsed structured output")
    if not isinstance(parsed, output_model):
        parsed = output_model.model_validate(parsed)
    return parsed
