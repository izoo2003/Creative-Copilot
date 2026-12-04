"""Check citation markers and numbers against this turn's tool output."""

from __future__ import annotations

import re
from dataclasses import dataclass

_CITE = re.compile(r"\[C(\d+)\]")
_AD_ID = re.compile(r"\bAD-\d+\b")
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(\s*[KkMm]|%)?"
)
_SNIPPET = 240


@dataclass(frozen=True)
class Review:
    answer: str
    citations: list[dict]
    unmatched_numbers: list[str]
    invalid_cites: list[str]


def review_answer(answer: str, passages: list[dict], grounded: str) -> Review:
    """Drop citation ids the search did not return, and list numbers it did not show."""
    known = {passage["cite_id"] for passage in passages}
    invalid: list[str] = []

    def replace(match: re.Match[str]) -> str:
        cite = f"C{match.group(1)}"
        if cite in known:
            return match.group(0)
        if cite not in invalid:
            invalid.append(cite)
        return ""

    cleaned = _tidy(_CITE.sub(replace, answer))
    citations = _citations(cleaned, passages)
    unmatched = unmatched_numbers(cleaned, grounded)
    return Review(cleaned, citations, unmatched, invalid)


def unmatched_numbers(answer: str, grounded: str) -> list[str]:
    """Numbers in the answer that never appear in the tool output.

    ``85,000``, ``85000``, and ``85K`` are the same value. A percent matches
    the percent figure or the same figure divided by 100.
    """
    available = _values(_scan_source(grounded))
    unmatched: list[str] = []
    seen: set[str] = set()
    for token, candidates in _answer_numbers(answer):
        if token in seen:
            continue
        seen.add(token)
        if any(_same(candidate, known) for candidate in candidates for known in available):
            continue
        unmatched.append(token)
    return unmatched


def _citations(answer: str, passages: list[dict]) -> list[dict]:
    by_id = {passage["cite_id"]: passage for passage in passages}
    citations: list[dict] = []
    seen: set[str] = set()
    for match in _CITE.finditer(answer):
        cite = f"C{match.group(1)}"
        if cite in seen or cite not in by_id:
            continue
        seen.add(cite)
        passage = by_id[cite]
        text = passage.get("text") or ""
        citations.append(
            {
                "cite_id": cite,
                "document_name": passage.get("document_name"),
                "page_start": passage.get("page_start"),
                "page_end": passage.get("page_end"),
                "section_title": passage.get("section_title"),
                "snippet": text[:_SNIPPET],
                "text": text,
            }
        )
    return citations


def _answer_numbers(answer: str) -> list[tuple[str, list[float]]]:
    found: list[tuple[str, list[float]]] = []
    for match in _NUMBER.finditer(_scan_source(answer)):
        body, suffix = match.group(1), match.group(2)
        token = match.group(0).strip()
        value = _parse(body, suffix)
        candidates = [value]
        if suffix and suffix.strip() == "%":
            candidates.append(value / 100)
        found.append((token, candidates))
    return found


def _values(text: str) -> list[float]:
    return [_parse(match.group(1), match.group(2)) for match in _NUMBER.finditer(text)]


def _scan_source(text: str) -> str:
    without_cites = _CITE.sub(" ", text)
    return _AD_ID.sub(" ", without_cites)


def _parse(body: str, suffix: str | None) -> float:
    value = float(body.replace(",", ""))
    if not suffix:
        return value
    mark = suffix.strip().upper()
    if mark == "K":
        return value * 1_000
    if mark == "M":
        return value * 1_000_000
    return value


def _same(left: float, right: float) -> bool:
    return abs(left - right) <= 1e-6 * max(1.0, abs(right))


def _tidy(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()
