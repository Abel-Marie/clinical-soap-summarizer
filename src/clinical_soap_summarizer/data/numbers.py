"""Spoken-number helpers shared by the simulator (number → words) and the extractor
(words → number)."""

from __future__ import annotations

import re

_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]


def _int_to_words(n: int) -> str:
    if n < 0:
        raise ValueError("negative numbers are not spoken in this simulator")
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return f"{_ONES[hundreds]} hundred" + (f" {_int_to_words(rest)}" if rest else "")
    thousands, rest = divmod(n, 1000)
    return f"{_int_to_words(thousands)} thousand" + (f" {_int_to_words(rest)}" if rest else "")


def number_to_words(x: float) -> str:
    """``7.5 -> 'seven point five'``, ``0.4 -> 'point four'``, ``500 -> 'five hundred'``."""
    if float(x).is_integer():
        return _int_to_words(int(x))
    whole, frac = f"{x}".split(".")
    digits = " ".join(_ONES[int(d)] for d in frac)
    head = "" if whole == "0" else _int_to_words(int(whole)) + " "
    return f"{head}point {digits}"


def format_number(x: float) -> str:
    """Render a number the way a note would: ``20.0 -> '20'``, ``7.5 -> '7.5'``."""
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


_WORD_VALUES: dict[str, int] = {w: i for i, w in enumerate(_ONES)}
_WORD_VALUES.update({w: 10 * i for i, w in enumerate(_TENS) if w != "_"})
_NUMBER_WORD = "|".join(
    sorted([*_WORD_VALUES, "hundred", "thousand", "point"], key=len, reverse=True)
)
_SEQ = re.compile(
    rf"\b(?:{_NUMBER_WORD})(?:[\s-]+(?:{_NUMBER_WORD}|and)\b)*\b(?<!\band)", re.IGNORECASE
)


def _parse_words(tokens: list[str]) -> float | None:
    if "point" in tokens:
        idx = tokens.index("point")
        whole = _parse_words(tokens[:idx]) if idx else 0.0
        frac_tokens = tokens[idx + 1 :]
        if whole is None or not frac_tokens or any(t not in _ONES[:10] for t in frac_tokens):
            return None
        return float(f"{int(whole)}." + "".join(str(_ONES.index(t)) for t in frac_tokens))
    total = 0
    current = 0
    seen = False
    for tok in tokens:
        if tok == "and":
            continue
        if tok == "hundred":
            current = max(current, 1) * 100
        elif tok == "thousand":
            total += max(current, 1) * 1000
            current = 0
        elif tok in _WORD_VALUES:
            current += _WORD_VALUES[tok]
        else:
            return None
        seen = True
    return float(total + current) if seen else None


def words_to_digits(text: str) -> str:
    """Replace spoken number sequences with digits: 'five hundred mg' -> '500 mg'."""

    def repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        tokens = [t for t in re.split(r"[\s-]+", raw.lower()) if t]
        value = _parse_words(tokens)
        if value is None:
            return raw
        return format_number(value)

    return _SEQ.sub(repl, text)
