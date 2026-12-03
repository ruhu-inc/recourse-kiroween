"""A firm's confirmed fees: an amount, an ISO currency and an optional label.

The owner sets them in the agent builder (confirmed like any other change), and
they are stored on each configuration version as a JSON array. The release
gate allows a reply to quote one of these fees exactly; the agent is told them
as part of the firm's authoritative configuration.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_FEES = 5
DEFAULT_CURRENCY = "NGN"


class Fee(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)
    label: str | None = Field(default=None, max_length=80)

    @field_validator("currency", mode="before")
    @classmethod
    def _iso(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip().upper() or DEFAULT_CURRENCY
            if not value.isascii() or not value.isalpha():
                raise ValueError("use a three-letter currency code, such as NGN")
        return value

    @field_validator("label", mode="before")
    @classmethod
    def _label(cls, value: object) -> object:
        if isinstance(value, str):
            return " ".join(value.split()) or None
        return value


def amount_text(amount: Decimal) -> str:
    """Decimal('25000.00') -> '25000'; Decimal('12.50') -> '12.5'."""
    text = format(amount.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def canonical(fees: list[Fee]) -> str:
    """The stored form: sorted keys, amounts as plain decimal strings."""
    if len(fees) > MAX_FEES:
        raise ValueError(f"set at most {MAX_FEES} fees")
    return json.dumps(
        [{"amount": amount_text(f.amount), "currency": f.currency,
          **({"label": f.label} if f.label else {})} for f in fees],
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )


def parse(raw: str | None) -> list[Fee]:
    """Stored fees, skipping anything malformed rather than failing a reply."""
    try:
        items: Any = json.loads(raw or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    out: list[Fee] = []
    for item in items[:MAX_FEES]:
        try:
            out.append(Fee.model_validate(item))
        except (ValueError, InvalidOperation):
            continue
    return out


def describe(fees: list[Fee]) -> str:
    """'First consultation: NGN 25,000; Contract review: NGN 50,000'."""
    parts = []
    for fee in fees:
        whole, _, frac = amount_text(fee.amount).partition(".")
        money = f"{fee.currency} {int(whole):,}" + (f".{frac}" if frac else "")
        parts.append(f"{fee.label}: {money}" if fee.label else money)
    return "; ".join(parts)
