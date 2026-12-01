"""Deterministic checks for one chat turn.

Numbers are compared after commas are ignored, so 85,000 and 85000 match.
"""

from __future__ import annotations

import re
from typing import Any

_AD_ID = re.compile(r"\bAD-\d+\b", re.IGNORECASE)
_CITE = re.compile(r"\[C\d+\]")
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(\s*[KkMm]|%)?"
)
_ABSTAIN = re.compile(
    r"does not mention|doesn't mention|does not cover|doesn't cover|"
    r"never mentions|no mention|is not in|isn't in|"
    r"do not mention|don't mention|not covered|not mentioned",
    re.IGNORECASE,
)
_PERIOD = re.compile(
    r"\d{4}-\d{2}-\d{2}"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b"
    r"|\blast month\b|\bthis month\b|\blast 30 days\b|\bpast 30 days\b",
    re.IGNORECASE,
)
_UNAVAILABLE = re.compile(
    r"\bn/?a\b|not available|no purchases|zero purchases|0 purchases|"
    r"not defined|undefined|\bnull\b|not comput|no cost per purchase|"
    r"cannot be|can't be|no figure|left out|excluded",
    re.IGNORECASE,
)
_INFINITY = re.compile(r"\binfinity\b|\binfinite\b", re.IGNORECASE)


def check_turn(
    spec: dict[str, Any],
    *,
    answer: str,
    tools_used: list[str],
    citations: list[dict],
    rows: list[dict] | None = None,
) -> list[str]:
    """Reasons this turn failed. An empty list is a pass."""
    reasons: list[str] = []
    if "expected_tools" in spec:
        reason = check_tools(tools_used, list(spec["expected_tools"]))
        if reason:
            reasons.append(reason)
    cite = spec.get("must_cite")
    if cite:
        reason = check_citation(
            citations,
            str(cite["document"]),
            page=cite.get("page"),
        )
        if reason:
            reasons.append(reason)
    if spec.get("must_mention_any"):
        reason = check_mention_any(answer, list(spec["must_mention_any"]))
        if reason:
            reasons.append(reason)
    if spec.get("must_mention_all"):
        reason = check_mention_all(answer, list(spec["must_mention_all"]))
        if reason:
            reasons.append(reason)
    if spec.get("must_abstain"):
        reason = check_abstain(answer, citations)
        if reason:
            reasons.append(reason)
    if spec.get("must_state_period"):
        reason = check_period(answer)
        if reason:
            reasons.append(reason)
    if spec.get("must_be_unavailable"):
        reason = check_unavailable(answer)
        if reason:
            reasons.append(reason)
    if spec.get("sql_golden"):
        reasons.extend(check_rows(answer, rows or [], list(spec["sql_golden"]["match"])))
    return reasons


def check_tools(used: list[str], expected: list[str]) -> str | None:
    if set(used) != set(expected):
        return f"tools {sorted(set(used))} != {sorted(set(expected))}"
    return None


def check_citation(citations: list[dict], document: str, *, page: int | None = None) -> str | None:
    matches = [item for item in citations if item.get("document_name") == document]
    if not matches:
        return f"no citation for {document}"
    if page is None:
        return None
    for item in matches:
        start = int(item.get("page_start") or 0)
        end = int(item.get("page_end") or start)
        if start <= page <= end:
            return None
    return f"no citation for {document} covering page {page}"


def check_mention_any(answer: str, keywords: list[str]) -> str | None:
    folded = answer.casefold()
    if any(keyword.casefold() in folded for keyword in keywords):
        return None
    return "answer missed every required phrase"


def check_mention_all(answer: str, keywords: list[str]) -> str | None:
    folded = answer.casefold()
    missing = [keyword for keyword in keywords if keyword.casefold() not in folded]
    if missing:
        return f"answer missed {', '.join(missing)}"
    return None


def check_abstain(answer: str, citations: list[dict]) -> str | None:
    if citations:
        return "abstain answer still has citations"
    if _ABSTAIN.search(answer):
        return None
    return "answer does not say the file is silent"


def check_period(answer: str) -> str | None:
    if _PERIOD.search(answer):
        return None
    return "answer does not state the period it used"


def check_unavailable(answer: str) -> str | None:
    if _INFINITY.search(answer):
        return "answer says infinity"
    if "AD-0021" not in answer.upper():
        return "answer does not name AD-0021"
    if _UNAVAILABLE.search(answer):
        return None
    return "answer does not treat the figure as unavailable"


def check_rows(answer: str, rows: list[dict], fields: list[str]) -> list[str]:
    if not rows:
        return ["golden query returned no rows"]
    reasons: list[str] = []
    for row in rows:
        for field in fields:
            value = row[field]
            if isinstance(value, str):
                if value.casefold() not in answer.casefold():
                    reasons.append(f"missing {field} {value}")
            elif not contains_number(answer, value):
                reasons.append(f"missing {field} {value}")
    return reasons


def contains_number(answer: str, expected: Any) -> bool:
    """True when the answer states this figure, ignoring thousands separators."""
    target = float(expected)
    return any(_close(found, target) for found in parsed_numbers(answer))


def parsed_numbers(text: str) -> list[float]:
    """Figures in the answer. Ad ids and citation markers are not figures."""
    cleaned = _AD_ID.sub(" ", _CITE.sub(" ", text))
    values: list[float] = []
    for match in _NUMBER.finditer(cleaned):
        body, suffix = match.group(1), match.group(2)
        values.append(_parse(body, suffix))
        if suffix and suffix.strip() == "%":
            values.append(_parse(body, None) / 100)
    return values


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


def _close(found: float, target: float) -> bool:
    if abs(found - target) <= 1e-6 * max(1.0, abs(target)):
        return True
    if abs(target) >= 50:
        return abs(found - target) <= 0.51
    return abs(found - target) <= 0.02 or round(found, 2) == round(target, 2)
