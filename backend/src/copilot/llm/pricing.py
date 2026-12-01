"""List price in USD per 1M tokens.

Rates are the Gemini paid-tier text prices published for December 2026.
gemini-3.6-flash rises on 1 January 2027; this table keeps the 2026 rate.
A model that is not listed uses the PRICE_* settings.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

_MILLION = Decimal("1000000")
_PLACES = Decimal("0.000001")


@dataclass(frozen=True)
class Rates:
    input_per_m: Decimal
    output_per_m: Decimal


# https://aistudio.google.com/docs/pricing
_LIST: dict[str, Rates] = {
    "gemini-3.5-flash-lite": Rates(Decimal("0.30"), Decimal("2.50")),
    "gemini-3.1-flash-lite": Rates(Decimal("0.25"), Decimal("1.50")),
    "gemini-3.6-flash": Rates(Decimal("0.75"), Decimal("3.75")),
    "gemini-embedding-001": Rates(Decimal("0.15"), Decimal("0")),
}


def cost_usd(
    model: str,
    *,
    kind: str,
    input_tokens: int,
    output_tokens: int,
    settings: Any | None = None,
) -> Decimal:
    """USD for one model call. Embeddings bill input tokens only."""
    rates = _LIST.get(model)
    if rates is None:
        rates = _fallback(kind, settings)
    total = (
        Decimal(input_tokens) * rates.input_per_m + Decimal(output_tokens) * rates.output_per_m
    ) / _MILLION
    return total.quantize(_PLACES)


def _fallback(kind: str, settings: Any | None) -> Rates:
    if settings is None:
        return Rates(Decimal("0"), Decimal("0"))
    if kind == "embed":
        return Rates(_decimal(getattr(settings, "price_embed_per_m", 0)), Decimal("0"))
    return Rates(
        _decimal(getattr(settings, "price_input_per_m", 0)),
        _decimal(getattr(settings, "price_output_per_m", 0)),
    )


def _decimal(value: Any) -> Decimal:
    try:
        number = Decimal(str(value))
    except Exception:
        return Decimal("0")
    if number < 0:
        return Decimal("0")
    return number
