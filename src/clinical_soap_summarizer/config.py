"""Runtime settings, read from the environment (prefix ``CSS_``) or a local ``.env`` file."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_MODEL = "claude-sonnet-5-5"
KNOWN_MODELS = ("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CSS_", env_file=".env", extra="ignore")

    data_dir: Path = REPO_ROOT / "data"
    seed: int = 42
    n_encounters: int = 200
    generator: Literal["template", "anthropic", "auto"] = "template"
    anthropic_model: str = DEFAULT_MODEL
    review_model: str = DEFAULT_MODEL
    rxnav_online: bool = False
    audit_log: Path | None = None

    @property
    def synthetic_dir(self) -> Path:
        return self.data_dir / "synthetic"

    @property
    def fixtures_dir(self) -> Path:
        return self.data_dir / "fixtures"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def audit_log_path(self) -> Path:
        return self.audit_log or (self.runs_dir / "audit_log.jsonl")

    @property
    def live_llm_available(self) -> bool:
        """True only when an API key is present; the live path is never required."""
        return bool(os.environ.get("ANTHROPIC_API_KEY"))

    def resolved_generator(self) -> Literal["template", "anthropic"]:
        if self.generator == "auto":
            return "anthropic" if self.live_llm_available else "template"
        return self.generator


def get_settings() -> Settings:
    return Settings()
