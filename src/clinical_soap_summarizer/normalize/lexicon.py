"""Drug-name lexicon: surface form (generic, brand, synonym) → normalised generic + RxCUI."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

DRUGS_YAML = Path(__file__).with_name("drugs.yaml")


@dataclass(frozen=True)
class DrugEntry:
    generic: str
    rxcui: str
    brands: tuple[str, ...]
    synonyms: tuple[str, ...]

    @property
    def surfaces(self) -> tuple[str, ...]:
        return (self.generic, *self.brands, *self.synonyms)


@dataclass(frozen=True)
class DrugMatch:
    generic: str
    rxcui: str
    surface: str
    start: int
    end: int


class DrugLexicon:
    def __init__(self, entries: list[DrugEntry]) -> None:
        self.entries = {e.generic: e for e in entries}
        self._by_surface: dict[str, DrugEntry] = {}
        for e in entries:
            for s in e.surfaces:
                self._by_surface[_key(s)] = e
        alternatives = sorted(self._by_surface, key=len, reverse=True)
        body = "|".join(_surface_pattern(s) for s in alternatives)
        self._pattern = re.compile(rf"(?<![\w-])(?:{body})(?![\w-])", re.IGNORECASE)

    def __contains__(self, generic: str) -> bool:
        return generic in self.entries

    def lookup(self, surface: str) -> DrugEntry | None:
        return self._by_surface.get(_key(surface))

    def find(self, text: str) -> list[DrugMatch]:
        out = []
        for m in self._pattern.finditer(text):
            entry = self._by_surface[_key(m.group(0))]
            out.append(DrugMatch(entry.generic, entry.rxcui, m.group(0), m.start(), m.end()))
        return out


def _key(surface: str) -> str:
    return re.sub(r"[\s-]+", " ", surface.strip().lower())


def _surface_pattern(key: str) -> str:
    return r"[\s-]+".join(re.escape(part) for part in key.split(" "))


@lru_cache
def load_lexicon(path: Path = DRUGS_YAML) -> DrugLexicon:
    with path.open(encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    entries = [
        DrugEntry(
            generic=d["generic"],
            rxcui=str(d["rxcui"]),
            brands=tuple(d.get("brands") or ()),
            synonyms=tuple(d.get("synonyms") or ()),
        )
        for d in raw["drugs"]
    ]
    return DrugLexicon(entries)
