from __future__ import annotations

from pathlib import Path

import pytest

from clinical_soap_summarizer.config import DEFAULT_MODEL, Settings


def test_defaults_are_offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    settings = Settings(data_dir=tmp_path)
    assert settings.generator == "template"
    assert settings.anthropic_model == DEFAULT_MODEL
    assert settings.rxnav_online is False
    assert settings.audit_log_path == tmp_path / "runs" / "audit_log.jsonl"


def test_auto_generator_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert Settings(generator="auto").resolved_generator() == "template"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    assert Settings(generator="auto").resolved_generator() == "anthropic"


def test_env_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CSS_N_ENCOUNTERS", "17")
    monkeypatch.setenv("CSS_ANTHROPIC_MODEL", "claude-haiku-5-5")
    settings = Settings()
    assert settings.n_encounters == 17
    assert settings.anthropic_model == "claude-haiku-5-5"
