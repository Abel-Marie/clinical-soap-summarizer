from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

import pytest

from clinical_soap_summarizer.data.catalog import DRUGS
from clinical_soap_summarizer.normalize import load_lexicon, units
from clinical_soap_summarizer.normalize.rxnorm import RxNavClient, RxNormNormalizer


@pytest.fixture(scope="module")
def norm() -> RxNormNormalizer:
    return RxNormNormalizer()


def test_kb_size_and_brand_mapping(norm: RxNormNormalizer) -> None:
    lex = load_lexicon()
    assert len(lex.entries) >= 50
    assert norm.normalize_name("Lipitor") == norm.normalize_name("atorvastatin")
    assert norm.normalize_name("Toprol XL").generic == "metoprolol"
    assert norm.normalize_name("z-pak").generic == "azithromycin"
    unknown = norm.normalize_name("madeupzumab")
    assert (unknown.rxcui, unknown.source) == (None, "unknown")


def test_kb_rxcuis_agree_with_simulator_catalog() -> None:
    lex = load_lexicon()
    for generic, spec in DRUGS.items():
        assert lex.entries[generic].rxcui == spec.rxcui, generic


@pytest.mark.parametrize(
    ("generic", "allergen", "conflict"),
    [
        ("amoxicillin", "penicillin", True),
        ("amoxicillin-clavulanate", "amoxicillin", True),
        ("azithromycin", "penicillin", False),
        ("sulfamethoxazole-trimethoprim", "sulfa", True),
        ("naproxen", "ibuprofen", True),
        ("tramadol", "codeine", True),
        ("cephalexin", "cephalexin", True),
        ("doxycycline", "latex", False),
    ],
)
def test_allergy_class_conflicts(
    norm: RxNormNormalizer, generic: str, allergen: str, conflict: bool
) -> None:
    assert (norm.allergy_conflict(generic, allergen) is not None) is conflict


def test_dose_range_daily_totals(norm: RxNormNormalizer) -> None:
    ok = norm.check_daily_dose("metformin", 1000, "mg", "BID")
    assert ok is not None and ok.in_range and ok.daily == 2000
    ten_x = norm.check_daily_dose("lisinopril", 100, "mg", "QD")
    assert ten_x is not None and not ten_x.in_range
    swapped = norm.check_daily_dose("levothyroxine", 88, "mg", "QD")
    assert swapped is not None and not swapped.in_range and swapped.daily == 88000
    assert norm.check_daily_dose("levothyroxine", 0.088, "mg", "QD").in_range  # type: ignore[union-attr]
    assert norm.check_daily_dose("insulin glargine", 20, "units", "QHS") is None


def test_every_simulated_regimen_is_inside_the_range_table(norm: RxNormNormalizer) -> None:
    for spec in DRUGS.values():
        for strength in spec.strengths:
            check = norm.check_daily_dose(
                spec.generic, strength, spec.unit, spec.frequency, spec.frequency == "PRN"
            )
            assert check is None or check.in_range, (spec.generic, strength)


@pytest.mark.parametrize(
    ("a", "ua", "b", "ub", "same"),
    [(0.1, "mg", 100, "mcg", True), (1, "g", 1000, "mg", True), (10, "mg", 10, "mcg", False)],
)
def test_unit_conversion(a: float, ua: str, b: float, ub: str, same: bool) -> None:
    assert units.same_amount(a, ua, b, ub) is same


def test_factor_detection() -> None:
    assert units.is_factor(units.amount_ratio(100, "mg", 10, "mg"), 10)
    assert units.is_factor(units.amount_ratio(1, "mg", 10, "mg"), 10)
    assert units.is_factor(units.amount_ratio(88, "mg", 88, "mcg"), 1000)
    assert not units.is_factor(units.amount_ratio(20, "mg", 10, "mg"), 10)
    assert units.amount_ratio(10, "units", 10, "mg") is None


def test_vital_unit_conversions() -> None:
    assert units.temp_in_f(37.0, "C") == pytest.approx(98.6)
    assert units.weight_in_lb(100, "kg") == pytest.approx(220.462)
    assert units.f_to_c(212) == pytest.approx(100)


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def test_rxnav_client_offline_by_default(tmp_path: Path) -> None:
    calls: list[str] = []

    def opener(url: str, timeout: float) -> Any:  # pragma: no cover - must not be called
        calls.append(url)
        raise AssertionError("network must not be used offline")

    client = RxNavClient(tmp_path / "rxnav.json", opener=opener)
    assert client.rxcui_for("madeupzumab") is None
    assert calls == []


def test_rxnav_client_online_uses_and_persists_cache(tmp_path: Path) -> None:
    calls: list[str] = []

    def opener(url: str, timeout: float) -> Any:
        calls.append(url)
        if "rxclass" in url:
            payload = {
                "rxclassDrugInfoList": {
                    "rxclassDrugInfo": [
                        {"rxclassMinConceptItem": {"className": "Beta-Lactam Antibacterials"}}
                    ]
                }
            }
        else:
            payload = {"idGroup": {"rxnormId": ["723"]}}
        return _FakeResponse(json.dumps(payload).encode())

    cache = tmp_path / "rxnav.json"
    client = RxNavClient(cache, online=True, opener=opener)
    assert client.rxcui_for("Amoxil") == "723"
    assert client.rxcui_for("Amoxil") == "723"
    assert client.classes_for("723") == ["beta-lactam antibacterials"]
    assert len(calls) == 2
    assert "name=Amoxil" in calls[0]
    # a fresh offline client is served from the persisted cache
    assert RxNavClient(cache).rxcui_for("amoxil") == "723"


def test_normalizer_falls_back_to_rxnav(tmp_path: Path) -> None:
    cache = tmp_path / "c.json"
    cache.write_text(json.dumps({"rxcui:newdrug": {"idGroup": {"rxnormId": ["999"]}}}))
    norm = RxNormNormalizer(rxnav=RxNavClient(cache))
    assert norm.normalize_name("NewDrug").rxcui == "999"
    assert norm.normalize_name("NewDrug").source == "rxnav"
