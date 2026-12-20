"""Versioned list-price cost estimates, kept separate from provider-reported cost.

An estimate is list price times the token counts the provider reported. It is reported in
its own column and never added to, or substituted for, ``cost_usd``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agent_eval.results import Attempt, ModelSummary, PricingInfo, Summary

TOKENS_PER_MILLION = 1_000_000


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelPrice(_StrictModel):
    input_per_million: float = Field(ge=0, allow_inf_nan=False)
    output_per_million: float = Field(ge=0, allow_inf_nan=False)


class PricingTable(_StrictModel):
    version: str = Field(pattern=r"^\d{4}-\d{2}$")
    currency: Literal["USD"] = "USD"
    source: str | None = None
    models: dict[str, ModelPrice] = Field(min_length=1)


def load_pricing(path: Path) -> PricingTable:
    """Read a versioned pricing file, refusing unknown fields and invalid prices."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return PricingTable.model_validate(data)
    except (ValidationError, yaml.YAMLError) as exc:
        exc.add_note(f"in {path}")
        raise


def estimate_cost(
    price: ModelPrice, input_tokens: int | None, output_tokens: int | None
) -> float | None:
    """List-price estimate in USD, or None unless both token counts were reported."""
    if input_tokens is None or output_tokens is None:
        return None
    return (
        input_tokens * price.input_per_million + output_tokens * price.output_per_million
    ) / TOKENS_PER_MILLION


def apply_pricing(summary: Summary, table: PricingTable, attempts: list[Attempt]) -> Summary:
    """A copy of ``summary`` with per-model estimates from ``table``.

    Only attempts whose model has a price and whose provider reported both token counts
    contribute; ``estimated_cost_attempts`` records how many did. Reported cost, tokens and
    every other field are left as they were.
    """
    models: list[ModelSummary] = []
    for model in summary.models:
        price = table.models.get(model.model)
        if price is None:
            models.append(model)
            continue
        estimates = [
            estimate
            for row in attempts
            if row.model == model.model
            and (estimate := estimate_cost(price, row.input_tokens, row.output_tokens)) is not None
        ]
        models.append(
            model.model_copy(
                update={
                    "estimated_cost_usd": sum(estimates) if estimates else None,
                    "estimated_cost_attempts": len(estimates),
                }
            )
        )
    return summary.model_copy(
        update={
            "models": models,
            "pricing": PricingInfo(version=table.version, source=table.source),
        }
    )
