"""RxNorm / RxClass normalisation with a local cached knowledge base and an optional RxNav client.

* :class:`RxNormNormalizer` answers every question the checklist asks (generic name + RxCUI,
  drug classes, allergy cross-reactivity, illustrative daily dose range) from local YAML files.
* :class:`RxNavClient` can look up names the local KB does not know against the public RxNav REST
  API (https://rxnav.nlm.nih.gov). It is **off by default** (``CSS_RXNAV_ONLINE=false``), caches
  every answer in a JSON file, and is never used by tests or the offline evaluation.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from clinical_soap_summarizer.normalize import units
from clinical_soap_summarizer.normalize.lexicon import DrugLexicon, load_lexicon

HERE = Path(__file__).parent
RXCLASS_YAML = HERE / "rxclass.yaml"
DOSE_RANGES_YAML = HERE / "dose_ranges.yaml"

Opener = Callable[..., Any]


@dataclass(frozen=True)
class NormalizedDrug:
    generic: str
    rxcui: str | None
    source: str  # "local", "rxnav", or "unknown"


@dataclass(frozen=True)
class DoseRange:
    min_daily: float
    max_daily: float
    unit: str


@dataclass(frozen=True)
class RangeCheck:
    in_range: bool
    daily: float
    unit: str
    range: DoseRange


class RxNavClient:
    """Minimal cached client for the public RxNav REST API (stdlib only)."""

    BASE_URL = "https://rxnav.nlm.nih.gov/REST"

    def __init__(
        self,
        cache_path: Path | None = None,
        *,
        online: bool = False,
        opener: Opener | None = None,
        timeout: float = 5.0,
    ) -> None:
        self.cache_path = cache_path
        self.online = online
        self._opener = opener or urllib.request.urlopen
        self.timeout = timeout
        self._cache: dict[str, Any] = {}
        if cache_path and cache_path.exists():
            self._cache = json.loads(cache_path.read_text(encoding="utf-8"))

    def _get(self, key: str, path: str, params: dict[str, str]) -> Any:
        if key in self._cache:
            return self._cache[key]
        if not self.online:
            return None
        url = f"{self.BASE_URL}/{path}?{urllib.parse.urlencode(params)}"
        with self._opener(url, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self._cache[key] = data
        if self.cache_path:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(json.dumps(self._cache, sort_keys=True), encoding="utf-8")
        return data

    def rxcui_for(self, name: str) -> str | None:
        data = self._get(f"rxcui:{name.lower()}", "rxcui.json", {"name": name, "search": "2"})
        ids = ((data or {}).get("idGroup") or {}).get("rxnormId") or []
        return str(ids[0]) if ids else None

    def classes_for(self, rxcui: str, rela_source: str = "ATC") -> list[str]:
        data = self._get(
            f"class:{rela_source}:{rxcui}",
            "rxclass/class/byRxcui.json",
            {"rxcui": rxcui, "relaSource": rela_source},
        )
        infos = ((data or {}).get("rxclassDrugInfoList") or {}).get("rxclassDrugInfo") or []
        names = {i["rxclassMinConceptItem"]["className"].lower() for i in infos}
        return sorted(names)


class RxNormNormalizer:
    def __init__(
        self,
        lexicon: DrugLexicon | None = None,
        rxnav: RxNavClient | None = None,
        rxclass_path: Path = RXCLASS_YAML,
        dose_ranges_path: Path = DOSE_RANGES_YAML,
    ) -> None:
        self.lexicon = lexicon or load_lexicon()
        self.rxnav = rxnav
        rx = yaml.safe_load(rxclass_path.read_text(encoding="utf-8"))
        self.class_members: dict[str, set[str]] = {k: set(v) for k, v in rx["classes"].items()}
        self.allergen_classes: dict[str, set[str]] = {
            k: set(v) for k, v in rx["allergen_classes"].items()
        }
        self._classes_of: dict[str, set[str]] = {}
        for cls, members in self.class_members.items():
            for m in members:
                self._classes_of.setdefault(m, set()).add(cls)
        dr = yaml.safe_load(dose_ranges_path.read_text(encoding="utf-8"))
        self.ranges = {k: DoseRange(**v) for k, v in dr["ranges"].items()}
        self.rxclass_version = str(rx["version"])
        self.dose_ranges_version = str(dr["version"])

    # ---------------------------------------------------------------- names
    def normalize_name(self, name: str) -> NormalizedDrug:
        entry = self.lexicon.lookup(name)
        if entry:
            return NormalizedDrug(entry.generic, entry.rxcui, "local")
        if self.rxnav is not None:
            rxcui = self.rxnav.rxcui_for(name)
            if rxcui:
                return NormalizedDrug(name.lower(), rxcui, "rxnav")
        return NormalizedDrug(name.lower(), None, "unknown")

    # -------------------------------------------------------------- classes
    def drug_classes(self, generic: str) -> set[str]:
        return set(self._classes_of.get(generic, set()))

    def allergy_classes(self, substance: str) -> set[str]:
        if substance in self.allergen_classes:
            return set(self.allergen_classes[substance])
        return self.drug_classes(substance)

    def allergy_conflict(self, generic: str, substance: str) -> str | None:
        """Reason string if prescribing ``generic`` conflicts with an allergy to ``substance``."""
        if generic == substance:
            return f"{generic} is the allergen itself"
        shared = self.drug_classes(generic) & self.allergy_classes(substance)
        if shared:
            return f"{generic} is in class {', '.join(sorted(shared))} ({substance} allergy)"
        return None

    # ----------------------------------------------------------- dose range
    def dose_range(self, generic: str) -> DoseRange | None:
        return self.ranges.get(generic)

    def check_daily_dose(
        self,
        generic: str,
        strength: float,
        unit: str,
        frequency: str | None,
        prn: bool = False,
    ) -> RangeCheck | None:
        """None when there is no range for the drug or the dose cannot be put in range units."""
        rng = self.ranges.get(generic)
        if rng is None:
            return None
        daily = units.daily_amount(strength, unit, frequency, prn)
        if daily is None:
            return None
        value = units.convert(daily[0], daily[1], rng.unit)
        if value is None:
            return None
        tol = 1e-9
        ok = rng.min_daily - tol <= value <= rng.max_daily + tol
        return RangeCheck(ok, value, rng.unit, rng)


@lru_cache
def default_normalizer() -> RxNormNormalizer:
    return RxNormNormalizer()
