"""Typed source models for provider-backed market reads."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


@dataclass(frozen=True)
class DatedFxRate:
    """Provider close on the observed day; inverted identifies a reciprocal ticker."""

    observed_on: date
    close: float
    inverted: bool = False


class FxRateSnapshot(BaseModel):
    """One directional FX observation, or one dated unsuccessful retrieval."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    base_currency: str = Field(pattern=r"^[A-Z]{3}$")
    quote_currency: str = Field(pattern=r"^[A-Z]{3}$")
    rate: float | None = Field(default=None, gt=0)
    rate_as_of: str | None = None
    availability: Literal["available", "unavailable"]
    source: Literal["yfinance", "identity"]
    retrieved_at: str
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_availability(self) -> FxRateSnapshot:
        retrieved = datetime.fromisoformat(self.retrieved_at.replace("Z", "+00:00"))
        if retrieved.tzinfo is None:
            raise ValueError("FX retrieval time must include a timezone")
        if self.rate_as_of is not None:
            observed = date.fromisoformat(self.rate_as_of)
            if observed > retrieved.date():
                raise ValueError("FX observation cannot be later than retrieval")
        if self.availability == "available":
            if self.rate is None or self.rate_as_of is None or self.source_issues:
                raise ValueError(
                    "available FX requires a dated rate and no source issues"
                )
        elif (
            self.rate is not None
            or self.rate_as_of is not None
            or not self.source_issues
        ):
            raise ValueError(
                "unavailable FX requires a reason and cannot contain a rate"
            )
        if self.base_currency == self.quote_currency:
            if self.source != "identity" or self.rate != 1.0:
                raise ValueError("same-currency FX must be the identity rate")
        elif self.source != "yfinance":
            raise ValueError("cross-currency FX requires a provider")
        return self


class MacroObservation(BaseModel):
    """One dated provider observation with explicit metric and entity identity."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    metric_id: Literal["inflation_rate", "risk_free_rate", "gdp_growth"]
    value_ratio: float = Field(
        description="Provider-normalized decimal ratio (0.025 = 2.5%)."
    )
    unit: Literal["ratio"] = "ratio"
    entity_id: str = Field(min_length=1)
    observation_date: str = Field(min_length=1)
    provider: Literal["openbb"] = "openbb"
    source_key: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_observation_date(self) -> MacroObservation:
        date.fromisoformat(self.observation_date)
        return self


class MacroContext(BaseModel):
    """Dated macroeconomic observations from one provider retrieval."""

    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    observations: list[MacroObservation] = Field(default_factory=list)
    source: Literal["openbb", "unavailable"] = "unavailable"
    retrieved_at: str | None = Field(
        None,
        description="UTC timestamp when the provider response was retrieved.",
    )
    source_issues: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_observation_identity(self) -> MacroContext:
        metric_ids = [observation.metric_id for observation in self.observations]
        if len(metric_ids) != len(set(metric_ids)):
            raise ValueError("macro observations must contain unique metric ids")
        if self.source == "unavailable" and self.observations:
            raise ValueError("unavailable macro context cannot contain observations")
        if self.source == "openbb" and not self.observations:
            raise ValueError("OpenBB macro context requires at least one observation")
        return self


__all__ = [
    "FxRateSnapshot",
    "MacroContext",
    "MacroObservation",
]
