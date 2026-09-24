"""Persisted json-render subset owned by Vestry's chart capability catalog."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MIME = "application/vnd.vestry.genui+json"


class UiModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ChartPoint(UiModel):
    label: str
    value: str
    evidence_id: str

    @model_validator(mode="after")
    def finite_value(self) -> ChartPoint:
        try:
            finite = Decimal(self.value).is_finite() and math.isfinite(
                float(self.value)
            )
        except (ValueError, InvalidOperation):
            finite = False
        if not finite:
            raise ValueError("chart value must be finite")
        return self


class ChartDataset(UiModel):
    title: str
    unit: str
    axis: Literal["time", "category"]
    points: tuple[ChartPoint, ...] = Field(min_length=1)


class UiElement(UiModel):
    type: Literal["Stack", "Grid", "LineChart", "PieChart"]
    props: dict[str, str | int]
    children: tuple[str, ...] = ()


class UiSpec(UiModel):
    root: str
    elements: dict[str, UiElement]
    state: dict[str, Any] = Field(default_factory=dict)


class GenUiDocument(UiModel):
    schema_version: Literal[1] = 1
    view_id: str
    revision: int = Field(ge=1)
    previous_artifact_id: str | None = None
    spec: UiSpec
    datasets: dict[str, ChartDataset]
    status: Literal["composing", "complete", "incomplete"] = "complete"

    @model_validator(mode="after")
    def validate_spec(self) -> GenUiDocument:
        root = self.spec.elements.get(self.spec.root)
        if root is None or root.type not in {"Stack", "Grid"}:
            raise ValueError("GenUI requires a layout root")
        visited: set[str] = set()
        used: set[str] = set()

        def visit(element_id: str) -> None:
            if element_id in visited or element_id not in self.spec.elements:
                raise ValueError("GenUI must be a tree without missing or shared nodes")
            visited.add(element_id)
            element = self.spec.elements[element_id]
            if element.type in {"Stack", "Grid"}:
                if element.type == "Stack" and element.props:
                    raise ValueError("invalid stack props")
                if element.type == "Grid" and (
                    set(element.props) != {"columns"}
                    or element.props["columns"] not in (2, 3)
                ):
                    raise ValueError("invalid grid props")
                for child in element.children:
                    visit(child)
                return
            if element.children or set(element.props) != {"datasetId"}:
                raise ValueError("chart requires a dataset binding and no children")
            dataset_id = element.props["datasetId"]
            if not isinstance(dataset_id, str) or dataset_id not in self.datasets:
                raise ValueError("unknown chart dataset")
            used.add(dataset_id)
            dataset = self.datasets[dataset_id]
            if element.type == "LineChart" and dataset.axis != "time":
                raise ValueError("line chart requires ordered time data")
            if element.type == "PieChart" and (
                dataset.axis != "category"
                or any(Decimal(p.value) < 0 for p in dataset.points)
                or sum(Decimal(p.value) for p in dataset.points) <= 0
            ):
                raise ValueError(
                    "pie chart requires nonnegative parts with a positive total"
                )

        visit(self.spec.root)
        if visited != set(self.spec.elements):
            raise ValueError("unreachable chart instance")
        if used != set(self.datasets):
            raise ValueError("unused chart datasets")
        return self

    @property
    def evidence_ids(self) -> frozenset[str]:
        return frozenset(
            p.evidence_id for d in self.datasets.values() for p in d.points
        )
