"""Canonical contracts for Vestry's persistent analysis command runtime."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
from collections.abc import Callable, Collection
from datetime import datetime
from decimal import Decimal, DecimalException, InvalidOperation
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from vestry.attribution.contracts import CanonicalQuantity
from vestry.attribution.formula_semantics import (
    contextual_quantity_signatures,
    declared_quantity_signature,
    evaluate_decimal_expression,
    expression_variables,
    infer_formula_quantity_signature,
    map_expression_variables,
    quantity_signature_payload,
)
from vestry.attribution.quantity_parser import normalize_visible_unit
from vestry.attribution.scope import formula_evidence_scope_payload
from vestry.canonical_json import canonical_json_bytes
from vestry.ledger.currencies import is_supported_currency, normalize_currency_code

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SHA256_PATTERN = r"^[a-f0-9]{64}$"
_DECIMAL_PATTERN = re.compile(r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$")
# Match the NAME tokens consumed by expression_variables, including Unicode.
ANALYSIS_VARIABLE_PATTERN = r"^[^\W\d]\w*$"
DEFAULT_ANALYSIS_OUTPUT_TOKENS = 2_000
# macOS /bin/sh is Bash 3.2: its heredocs ignore TMPDIR and fall back to
# the current directory. zsh supports an explicitly scoped TMPPREFIX.
DEFAULT_ANALYSIS_SHELL = "/bin/zsh" if sys.platform == "darwin" else "/bin/sh"


class AnalysisContract(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")


def sha256_hex(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def validate_identifier(value: str, *, label: str) -> str:
    if not _IDENTIFIER_PATTERN.fullmatch(value):
        raise ValueError(f"{label} contains unsupported characters")
    return value


def _validate_relative_path(value: str, *, label: str) -> str:
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not path.parts
        or any(part in {"", ".", ".."} for part in path.parts)
        or "\\" in value
    ):
        raise ValueError(f"{label} must stay inside its workspace directory")
    return value


def analysis_session_scope_id(*, owner_id: str, session_id: str) -> str:
    owner = owner_id.strip()
    session = session_id.strip()
    if not owner or not session:
        raise RuntimeError("analysis workspace requires an owned session")
    digest = sha256_hex(
        canonical_json_bytes(["analysis-session-scope-v2", owner, session])
    )
    return f"analysis_session_{digest[:40]}"


class AnalysisWorkspaceScope(AnalysisContract):
    """Opaque owner/session/ledger scope for one persistent workspace."""

    workspace_id: str = Field(min_length=1, max_length=128)
    session_scope_id: str = Field(min_length=1, max_length=128)
    ledger_scope_id: str = Field(min_length=1, max_length=128)
    scope_sha256: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(
        cls,
        *,
        workspace_id: str,
        session_scope_id: str,
        ledger_scope_id: str,
    ) -> AnalysisWorkspaceScope:
        payload = {
            "workspace_id": workspace_id,
            "session_scope_id": session_scope_id,
            "ledger_scope_id": ledger_scope_id,
        }
        return cls(**payload, scope_sha256=sha256_hex(canonical_json_bytes(payload)))

    @model_validator(mode="after")
    def validate_scope(self) -> AnalysisWorkspaceScope:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.session_scope_id, label="session_scope_id")
        validate_identifier(self.ledger_scope_id, label="ledger_scope_id")
        expected = sha256_hex(
            canonical_json_bytes(
                {
                    "workspace_id": self.workspace_id,
                    "session_scope_id": self.session_scope_id,
                    "ledger_scope_id": self.ledger_scope_id,
                }
            )
        )
        if self.scope_sha256 != expected:
            raise ValueError("analysis workspace scope hash is invalid")
        return self


class AnalysisDataFile(AnalysisContract):
    """One immutable host-projected data file available to every later command."""

    source_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
    media_type: str = Field(min_length=1, max_length=255)
    content_base64: str = Field(min_length=1)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)

    @classmethod
    def from_bytes(
        cls,
        *,
        source_id: str,
        relative_path: str,
        media_type: str,
        content: bytes,
        metadata: dict[str, JsonValue] | None = None,
    ) -> AnalysisDataFile:
        return cls(
            source_id=validate_identifier(source_id, label="source_id"),
            relative_path=_validate_relative_path(
                relative_path, label="data file path"
            ),
            media_type=media_type,
            content_base64=base64.b64encode(content).decode("ascii"),
            metadata={} if metadata is None else metadata,
            sha256=sha256_hex(content),
            byte_length=len(content),
        )

    @classmethod
    def from_json(
        cls,
        *,
        source_id: str,
        relative_path: str,
        data: JsonValue,
        metadata: dict[str, JsonValue] | None = None,
    ) -> AnalysisDataFile:
        return cls.from_bytes(
            source_id=source_id,
            relative_path=relative_path,
            media_type="application/json",
            content=canonical_json_bytes(data),
            metadata=metadata,
        )

    def content(self) -> bytes:
        return base64.b64decode(self.content_base64, validate=True)

    @model_validator(mode="after")
    def validate_content(self) -> AnalysisDataFile:
        validate_identifier(self.source_id, label="source_id")
        _validate_relative_path(self.relative_path, label="data file path")
        try:
            content = self.content()
        except (ValueError, TypeError) as exc:
            raise ValueError("analysis data content is not valid base64") from exc
        if len(content) != self.byte_length or sha256_hex(content) != self.sha256:
            raise ValueError("analysis data manifest does not match its content")
        return self


class AnalysisDataBinding(AnalysisContract):
    """Runtime-owned immutable identity for a projected data file."""

    source_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
    media_type: str = Field(min_length=1, max_length=255)
    metadata: dict[str, JsonValue] = Field(default_factory=dict)
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)

    @classmethod
    def from_data_file(cls, value: AnalysisDataFile) -> AnalysisDataBinding:
        return cls(
            source_id=value.source_id,
            relative_path=value.relative_path,
            media_type=value.media_type,
            metadata=value.metadata,
            sha256=value.sha256,
            byte_length=value.byte_length,
        )

    @model_validator(mode="after")
    def validate_binding(self) -> AnalysisDataBinding:
        validate_identifier(self.source_id, label="source_id")
        _validate_relative_path(self.relative_path, label="data file path")
        return self


class AnalysisWorkspaceFile(AnalysisContract):
    """Content identity for one mutable workspace file at a receipt boundary."""

    relative_path: str = Field(min_length=1, max_length=512)
    file_type: Literal["file", "symlink"]
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)
    link_target: str | None = Field(default=None, max_length=4096)

    @model_validator(mode="after")
    def validate_file(self) -> AnalysisWorkspaceFile:
        _validate_relative_path(self.relative_path, label="workspace file path")
        if self.file_type == "symlink" and self.link_target is None:
            raise ValueError("workspace symlink requires its link target")
        if self.file_type == "file" and self.link_target is not None:
            raise ValueError("workspace regular file cannot have a link target")
        return self


def analysis_data_manifest_sha256(values: tuple[AnalysisDataBinding, ...]) -> str:
    ordered = sorted(
        (item.model_dump(mode="json") for item in values),
        key=lambda item: (str(item["relative_path"]), str(item["source_id"])),
    )
    return sha256_hex(canonical_json_bytes(ordered))


def analysis_workspace_manifest_sha256(
    values: tuple[AnalysisWorkspaceFile, ...],
) -> str:
    ordered = sorted(
        (item.model_dump(mode="json") for item in values),
        key=lambda item: str(item["relative_path"]),
    )
    return sha256_hex(canonical_json_bytes(ordered))


class AnalysisDerivationInput(AnalysisContract):
    """A field in a host-bound input, never a program-authored evidence identity."""

    name: str = Field(min_length=1)
    locator: str | None = Field(default=None, min_length=1)

    @model_validator(mode="before")
    @classmethod
    def resolve_name(cls, value: object) -> object:
        # Scalar bindings and batch outputs need only a name. The object form
        # remains necessary to select a field from a bound record/result, and
        # preserves the canonical encoding of existing execution receipts.
        return {"name": value} if isinstance(value, str) else value


class AnalysisDerivation(AnalysisContract):
    expression: str = Field(min_length=1)
    inputs: tuple[AnalysisDerivationInput, ...] = Field(min_length=1)
    precision: int = Field(default=28, ge=1)
    rounding_mode: str = "ROUND_HALF_EVEN"


def normalize_analysis_derivation_inputs(
    expression: str,
    declared_refs: list[JsonValue] | None,
    *,
    record_input_names: Collection[str] = (),
) -> tuple[list[JsonValue], bool]:
    """One dependency rule for direct recipe binding and result ingestion."""
    variables = expression_variables(expression)
    inferred = not declared_refs or (
        bool(variables)
        and not any(re.fullmatch(r"x\d+", token.string) for token in variables)
        and (
            all(token.string not in record_input_names for token in variables)
            or not any(
                isinstance(ref, dict) and ref.get("locator") for ref in declared_refs
            )
        )
    )
    return (
        [{"name": name} for name in dict.fromkeys(token.string for token in variables)]
        if inferred
        else declared_refs,
        inferred,
    )


def resolve_analysis_derivation_inputs(
    derivation: AnalysisDerivation,
    *,
    data_files: tuple[AnalysisDataBinding, ...],
    input_paths: dict[str, str],
    output_resolver: Callable[[str], dict[str, JsonValue]] | None = None,
) -> tuple[dict[str, JsonValue], ...]:
    """Resolve only fields projected by the host for this command's inputs."""
    files = {item.relative_path: item for item in data_files}
    resolved: list[dict[str, JsonValue]] = []
    for reference in derivation.inputs:
        binding = files.get(input_paths.get(reference.name, ""))
        if binding is None and output_resolver is not None:
            output = output_resolver(reference.name)
            if reference.locator is not None:
                raise ValueError(
                    "a local output reference cannot specify a source locator"
                )
            resolved.append(output)
            continue
        if binding is None:
            raise ValueError(
                f"derivation input {reference.name!r} is not bound; supply it in inputs"
            )
        locator = reference.locator or binding.metadata.get("selected_locator")
        fields = binding.metadata.get("quantity_evidence", [])
        matches = (
            [
                item
                for item in fields
                if isinstance(item, dict) and item.get("locator") == locator
            ]
            if isinstance(fields, list)
            else []
        )
        if len(matches) != 1:
            raise ValueError(
                f"derivation input {reference.name!r} locator {locator!r} "
                "must identify one numeric source field"
            )
        resolved.append(matches[0])
    ids = [item.get("evidence_id") or f"local:{item['locator']}" for item in resolved]
    if len(set(ids)) != len(ids):
        raise ValueError(
            "derivation inputs repeat a source field; reuse its xN variable"
        )
    return tuple(resolved)


def _materialize_analysis_value(
    payload: dict[str, JsonValue],
    *,
    data_files: tuple[AnalysisDataBinding, ...],
    input_paths: dict[str, str],
    require_source_derivations: bool = False,
    output_resolver: Callable[[str], dict[str, JsonValue]] | None = None,
) -> tuple[dict[str, JsonValue], tuple[dict[str, JsonValue], ...]]:
    """New output ingestion: compute against source fields before issuing a receipt.

    Historical receipts decode directly as AnalysisValue and keep their hashes.
    Executable scripts still own arbitrary analysis and artifacts; exact derived
    numbers use the same Decimal evaluator as the final attribution validator.
    """
    result = dict(payload)
    # Display precision is not a second arithmetic contract. New outputs keep
    # exact values; rounding belongs in the expression. Saved receipts decode
    # directly as AnalysisValue, preserving their historical content hashes.
    result.pop("precision", None)
    result.pop("rounding", None)
    if isinstance(result.get("currency"), str):
        result["currency"] = normalize_currency_code(result["currency"])
    unit = result.get("unit")
    if isinstance(unit, str):
        numerator, separator, denominator = unit.partition("/")
        numerator = normalize_visible_unit(numerator)
        if separator and is_supported_currency(numerator):
            period = normalize_visible_unit(denominator)
            if not period or result.get("per_unit") not in {None, period}:
                raise ValueError("analysis unit and per_unit declare different units")
            result["per_unit"] = period
            unit = numerator
        else:
            unit = normalize_visible_unit(unit)
        result["unit"] = unit
    if isinstance(unit, str) and is_supported_currency(unit):
        currency = normalize_currency_code(unit)
        if result.get("currency") not in {None, currency}:
            raise ValueError("analysis currency and unit declare different currencies")
        result["currency"] = currency
        result.pop("unit")
    elif unit == "currency" and result.get("currency"):
        result.pop("unit")
    raw_derivation = result.get("derivation")
    if raw_derivation is None:
        if result.get("kind", "derived") == "derived" and (
            require_source_derivations
            or any(item.metadata.get("quantity_evidence") for item in data_files)
        ):
            raise ValueError(
                f"value {result.get('key')!r} requires a source expression; "
                "reading or declaring an input alone does not verify the calculation"
            )
        return result, ()
    if isinstance(raw_derivation, dict):
        expression = raw_derivation.get("expression")
        if isinstance(expression, str):
            # Bind authored identifiers before parsing arithmetic. An input such
            # as 'raise' is a source name, not a Python control-flow keyword.
            variables = expression_variables(expression)
            if (
                not variables
                and not raw_derivation.get("inputs")
                and result.get("kind", "derived") in {"derived", "simulation"}
            ):
                # Constant arithmetic does not turn assumptions into source-backed
                # arithmetic. Reuse the existing parameter representation;
                # dependent results already preserve its simulation identity.
                value, _, _ = evaluate_decimal_expression(expression, ())
                result.pop("derivation")
                result["kind"] = "simulation"
                if not result.get("currency"):
                    result.setdefault("unit", "scalar")
                result["value"] = format(
                    value.copy_abs() if value.is_zero() else value, "f"
                )
                return result, ()
            if not variables:
                raise ValueError(
                    "The expression contains only numbers and no source references. "
                    "Use the returned vN references for actual source amounts. "
                    "An assumed parameter uses kind=simulation and a literal "
                    "expression; marking "
                    "copied ledger amounts as simulation does not bind those sources."
                )
            scalar_paths = {
                item.relative_path
                for item in data_files
                if item.metadata.get("selection") == "value"
            }
            # Named formulas already identify their dependencies. An additional
            # scalar input list cannot redefine them or reselect their fields.
            # Positional formulas and record locators retain their mapping.
            input_refs, inferred_inputs = normalize_analysis_derivation_inputs(
                expression,
                raw_derivation.get("inputs"),
                record_input_names={
                    name
                    for name, path in input_paths.items()
                    if path not in scalar_paths
                },
            )
            raw_derivation = {**raw_derivation, "inputs": input_refs}
            declared_inputs = AnalysisDerivation.model_validate(
                raw_derivation, strict=False
            ).inputs
            names = [entry.name for entry in declared_inputs]
            ordinals = {
                name: f"x{index}"
                for index, name in enumerate(names)
                if names.count(name) == 1
                and (inferred_inputs or re.fullmatch(r"x\d+", name) is None)
            }
            # Lower authored names once into the existing proof format. Keep
            # literal text intact rather than round-tripping through floats.
            # Function calls are excluded from variable tokens, so an input
            # named 'round' cannot rewrite the function call itself.
            expression = map_expression_variables(
                expression, lambda name: ordinals.get(name, name)
            )
            raw_derivation = {
                **raw_derivation,
                "expression": expression,
            }
            result["derivation"] = raw_derivation
    derivation = AnalysisDerivation.model_validate(raw_derivation, strict=False)
    inputs = resolve_analysis_derivation_inputs(
        derivation,
        data_files=data_files,
        input_paths=input_paths,
        output_resolver=output_resolver,
    )
    if any(item.get("analysis_value_kind") == "simulation" for item in inputs):
        # Arithmetic verifies the conditional result, not the premise. Carry
        # the existing simulation identity through every dependent output.
        result["kind"] = "simulation"
        scenarios = {
            item["quantity"].get("scenario_id")
            for item in inputs
            if item["quantity"].get("scenario_id")
        }
        if len(scenarios) == 1:
            result.setdefault("scenario_id", next(iter(scenarios)))
    quantities = tuple(
        CanonicalQuantity.model_validate(item["quantity"], strict=False)
        for item in inputs
    )
    periods = {
        item.temporal_scope
        for item in quantities
        if item.semantic_role != "formula_constant"
    }
    if len(periods) == 1 and None not in periods:
        result.setdefault("temporal_scope", next(iter(periods)))
    try:
        value, used, _ = evaluate_decimal_expression(
            derivation.expression,
            tuple(item.decimal_value for item in quantities),
            precision=derivation.precision,
            rounding_mode=derivation.rounding_mode,
        )
    except DecimalException as exc:
        raise ValueError(f"derivation arithmetic failed: {type(exc).__name__}") from exc
    if used != set(range(len(inputs))):
        raise ValueError(
            "derivation must use every declared input as x0, x1, ...; "
            "copied constants are not source bindings"
        )
    signatures = contextual_quantity_signatures(
        derivation.expression,
        quantities,
        tuple(bool(item.get("source_text_locator")) for item in inputs),
        output_unit=result.get("unit"),
        output_currency=result.get("currency"),
        output_per_unit=result.get("per_unit"),
    )
    signature = infer_formula_quantity_signature(
        derivation.expression,
        signatures,
        simulation_literals=result.get("kind") == "simulation",
        output_per_unit=result.get("per_unit"),
        output_signature=(
            declared_quantity_signature(
                unit=result.get("unit") or "currency",
                currency=result.get("currency"),
                per_unit=result.get("per_unit"),
            )
            # Currency names the numerator, not a missing time denominator.
            # Omitted cadence inherits the formula. Only an explicit cadence
            # (including null for a total) can type a standalone time factor.
            if result.get("unit") or (result.get("currency") and "per_unit" in result)
            else None
        ),
    )
    expected = declared_quantity_signature(
        unit=result.get("unit") or ("currency" if result.get("currency") else "scalar"),
        currency=result.get("currency"),
        per_unit=result.get("per_unit"),
    )
    actual = quantity_signature_payload(signature)
    declared = {
        **({"unit": expected[1]} if result.get("unit") else {}),
        **({"currency": expected[2]} if result.get("currency") else {}),
        **({"per_unit": expected[3]} if "per_unit" in result else {}),
    }
    # Scalar/1 names the same unscaled unit as a dimensionless ratio.
    # Keep the inferred ratio identity; percentages and time units remain distinct.
    if declared.get("unit") == "1" and signature[:4] == ("ratio", "ratio", None, None):
        declared["unit"] = "ratio"
    if any(actual[field] != identity for field, identity in declared.items()):
        raise ValueError(
            "Declared output identity conflicts with source arithmetic: "
            + json.dumps(
                {
                    "declared": declared,
                    "inferred": actual,
                    "operands": [quantity_signature_payload(s) for s in signatures],
                }
            )
            + ". Raw text without a unit or cadence is untyped. Bind source-derived "
            "amounts/rates with their interpreted currency and cadence in the same "
            "batch before dividing them; cash / monthly expense has month units, "
            "but a ratio of period totals does not. Bind a duration assumption "
            "for period conversions. Do not retry an unchanged expression or "
            "relabel its result."
        )
    dimension, unit, currency, per_unit, measure = signature
    # The expression owns its exact value and quantity identity together.
    # Authoring a different unit cannot relabel or convert source arithmetic.
    result["currency"] = currency
    result["unit"] = None if currency else unit
    result["per_unit"] = per_unit
    result["measure"] = measure or (dimension if not currency else None)
    # A formula's value is an output, not a second model-authored input.
    result["value"] = format(value.copy_abs() if value.is_zero() else value, "f")
    result.setdefault("calculation_method", "decimal-expression-v1")
    return result, inputs


def materialize_analysis_values(
    values: list[JsonValue],
    *,
    data_files: tuple[AnalysisDataBinding, ...],
    input_paths: dict[str, str],
    require_source_derivations: bool = False,
) -> tuple[list[JsonValue], dict[str, dict[str, JsonValue]], tuple[str, ...]]:
    """Resolve a result batch once, including forward references and cycles.

    Inputs keep their host-owned identities; local dependencies keep their
    values.N.value locators for the existing attribution graph to bind.
    """
    indices: dict[str, int] = {}
    for index, value in enumerate(values):
        if not isinstance(value, dict) or not isinstance(value.get("key"), str):
            raise ValueError("analysis values require an object with a string key")
        if not re.fullmatch(ANALYSIS_VARIABLE_PATTERN, value["key"]):
            raise ValueError("analysis value keys must be expression identifiers")
        if value["key"] in indices:
            if values[indices[value["key"]]] == value:
                continue
            raise ValueError("analysis value keys must be unique")
        indices[value["key"]] = index
    active: set[str] = set()
    failures: dict[str, str] = {}
    published: dict[str, dict[str, JsonValue]] = {}
    local: dict[str, dict[str, JsonValue]] = {}

    def resolve_output(name: str) -> dict[str, JsonValue]:
        if name not in indices:
            raise ValueError(f"derivation input {name!r} is not bound or a result key")
        if name in failures:
            raise ValueError(failures[name])
        if name in active:
            raise ValueError(f"analysis derivation cycle at {name!r}")
        raw_value = values[indices[name]]
        if not raw_value.get("derivation") and raw_value.get("kind") != "simulation":
            raise ValueError(
                f"referenced output {name!r} requires its own source derivation"
            )
        if name not in published:
            active.add(name)
            try:
                payload, inputs = _materialize_analysis_value(
                    raw_value,
                    data_files=data_files,
                    input_paths=input_paths,
                    require_source_derivations=require_source_derivations,
                    output_resolver=resolve_output,
                )
                value = AnalysisValue.model_validate(payload, strict=False)
                is_parameter = value.kind == "simulation" and value.derivation is None
                signature = declared_quantity_signature(
                    unit="currency" if value.currency else value.unit,
                    currency=value.currency,
                    per_unit=value.per_unit,
                )
                quantity = CanonicalQuantity(
                    decimal_value=Decimal(value.value),
                    dimension=signature[0],
                    canonical_unit=signature[1],
                    currency=value.currency,
                    per_unit=value.per_unit,
                    measure=value.measure,
                    temporal_scope=value.temporal_scope,
                    entity_scope=value.entity_scope,
                    aggregation=value.aggregation,
                    scenario_id=value.scenario_id,
                    semantic_role="formula_constant" if is_parameter else "observation",
                )
                scope = formula_evidence_scope_payload(inputs)
                local[name] = {
                    "locator": f"values.{indices[name]}.value",
                    "quantity": quantity.model_dump(mode="json"),
                    "source_authority": (
                        "parametric_unattributed"
                        if is_parameter
                        else "current_run_derivation"
                    ),
                    "analysis_value_kind": value.kind,
                    **(
                        {"source_text_locator": inputs[0]["source_text_locator"]}
                        if value.derivation is not None
                        and value.derivation.expression.strip() == "x0"
                        and len(inputs) == 1
                        and inputs[0].get("source_text_locator")
                        else {}
                    ),
                    **(
                        {"is_partial": True}
                        if any(
                            item.get("is_partial") is True
                            or item.get("period_state") == "current_partial"
                            for item in inputs
                        )
                        else {}
                    ),
                    **(
                        {
                            "scope_payload": {
                                key: item
                                for key, item in scope.items()
                                if key != "scope_fingerprint"
                            },
                            "scope_fingerprint": scope["scope_fingerprint"],
                        }
                        if scope is not None
                        else {}
                    ),
                }
                published[name] = payload
            except ValueError as exc:
                message = str(exc)
                # A dependency owns its failure. Reuse that root diagnostic
                # rather than recomputing and prefixing it at every ancestor.
                if message not in failures.values():
                    message = f"value {name!r}: {message}"
                failures[name] = message
                raise ValueError(message) from exc
            finally:
                active.remove(name)
        return local[name]

    # Source-free observations remain execution-backed outputs. They are not
    # promoted to source inputs simply by another value referring to their key.
    errors: list[str] = []
    for name, index in indices.items():
        try:
            if (
                not values[index].get("derivation")
                and values[index].get("kind") != "simulation"
            ):
                payload, _ = _materialize_analysis_value(
                    values[index],
                    data_files=data_files,
                    input_paths=input_paths,
                    require_source_derivations=require_source_derivations,
                )
                AnalysisValue.model_validate(payload, strict=False)
                published[name] = payload
            else:
                resolve_output(name)
        except ValueError as exc:
            errors.append(str(exc))
    accepted = [name for name in indices if name in published]
    # Published locators address the surviving result list, including when a
    # rejected sibling preceded a valid forward dependency in program output.
    for index, name in enumerate(accepted):
        if name in local:
            local[name]["locator"] = f"values.{index}.value"
    return [published[name] for name in accepted], local, tuple(dict.fromkeys(errors))


class AnalysisValue(AnalysisContract):
    """A numeric output and, when supplied, its source-bound Decimal derivation."""

    key: str = Field(min_length=1, max_length=128)
    label: str | None = Field(default=None, min_length=1, max_length=256)
    value: str
    unit: str | None = Field(default=None, min_length=1, max_length=64)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    kind: Literal["derived", "simulation", "observation"] = "derived"
    measure: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        exclude_if=lambda value: value is None,
    )
    calculation_method: str = Field(
        default="analysis-execution-v1", min_length=1, max_length=256
    )
    entity_id: str | None = Field(default=None, min_length=1, max_length=256)
    period_id: str | None = Field(default=None, min_length=1, max_length=256)
    temporal_scope: str | None = Field(default=None, min_length=1, max_length=512)
    entity_scope: str | None = Field(default=None, min_length=1, max_length=512)
    aggregation: str | None = Field(default=None, min_length=1, max_length=128)
    scenario_id: str | None = Field(default=None, min_length=1, max_length=256)
    per_unit: str | None = Field(default=None, min_length=1, max_length=128)
    group: str | None = Field(default=None, min_length=1, max_length=128)
    precision: int | None = Field(default=None, ge=0, le=28)
    rounding: str | None = Field(default=None, min_length=1, max_length=64)
    # Omitted defaults remain transparent to historical content/receipt hashes.
    derivation: AnalysisDerivation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    # Historical receipt payloads include this field in their content hash.
    # Keep decoding it until those persisted receipts are migrated; new program
    # output does not author it and evidence consumers must not infer semantics.
    scope_relation: Literal["same_scope", "comparison"] = "same_scope"

    @model_validator(mode="after")
    def validate_numeric_value(self) -> AnalysisValue:
        if not _DECIMAL_PATTERN.fullmatch(self.value):
            raise ValueError("analysis value is not a canonical decimal string")
        try:
            decimal_value = Decimal(self.value)
        except InvalidOperation as exc:
            raise ValueError("analysis value is not a decimal number") from exc
        if not decimal_value.is_finite():
            raise ValueError("analysis values must be finite")
        if decimal_value.is_zero() and self.value.startswith("-"):
            raise ValueError("analysis value cannot use negative zero")
        fractional_digits = (
            len(self.value.rsplit(".", 1)[1]) if "." in self.value else 0
        )
        if self.precision is not None and fractional_digits != self.precision:
            raise ValueError("analysis value does not match its declared precision")
        if self.currency is not None:
            if normalize_currency_code(self.currency) != self.currency:
                raise ValueError(
                    "analysis value currency must be a canonical ISO 4217 code"
                )
            if self.unit is not None:
                raise ValueError("analysis value must use currency or unit, not both")
            if (self.measure or "").casefold() in {
                "percentage",
                "percent",
                "ratio",
                "count",
                "record_count",
            }:
                raise ValueError(
                    f"analysis measure {self.measure!r} is non-monetary; remove "
                    "currency and declare unit=percent, scalar, or count as appropriate"
                )
        elif self.unit is None:
            raise ValueError("analysis value must declare currency or unit")
        return self


class AnalysisArtifactRegistration(AnalysisContract):
    artifact_id: str = Field(min_length=1, max_length=128)
    relative_path: str = Field(min_length=1, max_length=512)
    mime_type: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_registration(self) -> AnalysisArtifactRegistration:
        validate_identifier(self.artifact_id, label="artifact_id")
        _validate_relative_path(self.relative_path, label="artifact path")
        return self


class AnalysisArtifact(AnalysisArtifactRegistration):
    sha256: str = Field(pattern=_SHA256_PATTERN)
    byte_length: int = Field(ge=0)


class AnalysisStructuredOutput(AnalysisContract):
    """Optional structured values and artifacts emitted by the program."""

    values: tuple[AnalysisValue, ...] = ()
    artifacts: tuple[AnalysisArtifactRegistration, ...] = ()

    @model_validator(mode="after")
    def validate_unique_outputs(self) -> AnalysisStructuredOutput:
        value_keys = [item.key for item in self.values]
        artifact_ids = [item.artifact_id for item in self.artifacts]
        if len(value_keys) != len(set(value_keys)):
            raise ValueError("analysis value keys must be unique")
        if len(artifact_ids) != len(set(artifact_ids)):
            raise ValueError("analysis artifact IDs must be unique")
        return self


def analysis_published_output_sha256(
    *,
    values: tuple[AnalysisValue, ...],
    artifacts: tuple[AnalysisArtifact, ...],
) -> str:
    """Hash the runtime-materialized values and artifact content identities."""

    return sha256_hex(
        canonical_json_bytes(
            {
                "values": [item.model_dump(mode="json") for item in values],
                "artifacts": [item.model_dump(mode="json") for item in artifacts],
            }
        )
    )


class AnalysisLogSnapshot(AnalysisContract):
    """Only output not returned by an earlier exec/write call."""

    text: str = ""
    total_bytes: int = Field(default=0, ge=0)
    omitted_bytes: int = Field(default=0, ge=0)


class AnalysisExecutionPolicy(AnalysisContract):
    """Process and workspace resource budgets owned by application composition."""

    terminate_grace_seconds: float = Field(default=0.5, gt=0.0, le=10.0)
    wall_time_seconds: float = Field(default=300.0, ge=1.0, le=3600.0)
    cpu_time_seconds: int = Field(default=240, ge=1, le=3600)
    memory_bytes: int = Field(default=2 * 1024**3, ge=128 * 1024**2)
    max_processes: int = Field(default=64, ge=1, le=256)
    max_open_files: int = Field(default=256, ge=32, le=4096)
    max_file_bytes: int = Field(default=256 * 1024**2, ge=1024**2)
    max_workspace_bytes: int = Field(default=1024**3, ge=16 * 1024**2)
    max_output_bytes: int = Field(default=1024**2, ge=4096, le=16 * 1024**2)
    # The request default is concise; explicit diagnostic reads may expand up
    # to the original policy ceiling.
    max_output_tokens: int = Field(default=10_000, ge=1, le=262_144)
    workspace_ttl_seconds: int = Field(default=7 * 24 * 3600, ge=3600)


type AnalysisStatus = Literal["running", "succeeded", "failed", "cancelled"]
type AnalysisExecutionErrorCode = Literal[
    "command_execution_failed",
    "analysis_result_invalid",
    "analysis_timeout",
    "analysis_resource_limit",
    "analysis_runtime_prepare_failed",
    "analysis_launch_failed",
    "analysis_runtime_finalize_failed",
    "analysis_interrupted",
    "analysis_cancelled",
]

ANALYSIS_REPAIRABLE_FAILURE_CODES = frozenset(
    {"command_execution_failed", "analysis_result_invalid"}
)
ANALYSIS_DEPENDENCY_FAILURE_CODES = frozenset(
    {
        "analysis_timeout",
        "analysis_resource_limit",
        "analysis_runtime_prepare_failed",
        "analysis_launch_failed",
        "analysis_runtime_finalize_failed",
        "analysis_interrupted",
    }
)
ANALYSIS_FAILURE_ERROR_CODES = (
    ANALYSIS_REPAIRABLE_FAILURE_CODES | ANALYSIS_DEPENDENCY_FAILURE_CODES
)


class AnalysisExecutionReceipt(AnalysisContract):
    """Host-authored provenance receipt for one completed command."""

    schema_version: Literal[1] = 1
    execution_id: str = Field(min_length=1, max_length=128)
    workspace_scope: AnalysisWorkspaceScope
    command: str = Field(min_length=1, max_length=1024 * 1024)
    command_sha256: str = Field(pattern=_SHA256_PATTERN)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1, max_length=512)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    input_paths: dict[str, str] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    data_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    workspace_input_files: tuple[AnalysisWorkspaceFile, ...] = ()
    workspace_input_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    workspace_output_files: tuple[AnalysisWorkspaceFile, ...] = ()
    workspace_output_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    published_output_sha256: str = Field(pattern=_SHA256_PATTERN)
    runner_version: str = Field(min_length=1, max_length=64)
    runtime_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    sandbox_policy_sha256: str = Field(pattern=_SHA256_PATTERN)
    dependency_fingerprint: str = Field(pattern=_SHA256_PATTERN)
    started_at: datetime
    finished_at: datetime
    duration_ms: int = Field(ge=0)
    exit_code: int
    receipt_sha256: str = Field(pattern=_SHA256_PATTERN)

    @classmethod
    def create(cls, **values: object) -> AnalysisExecutionReceipt:
        payload = dict(values)
        payload.pop("receipt_sha256", None)
        provisional = cls.model_construct(receipt_sha256="0" * 64, **payload)
        hash_payload = provisional.model_dump(mode="json", exclude={"receipt_sha256"})
        return cls(
            **payload,
            receipt_sha256=sha256_hex(canonical_json_bytes(hash_payload)),
        )

    @model_validator(mode="after")
    def validate_receipt(self) -> AnalysisExecutionReceipt:
        validate_identifier(self.execution_id, label="execution_id")
        if sha256_hex(self.command.encode("utf-8")) != self.command_sha256:
            raise ValueError("analysis receipt command hash is invalid")
        if analysis_data_manifest_sha256(self.data_files) != self.data_manifest_sha256:
            raise ValueError("analysis receipt data manifest hash is invalid")
        if any(
            path not in {item.relative_path for item in self.data_files}
            for path in self.input_paths.values()
        ):
            raise ValueError("analysis receipt input path is outside its data manifest")
        if (
            analysis_workspace_manifest_sha256(self.workspace_input_files)
            != self.workspace_input_manifest_sha256
        ):
            raise ValueError(
                "analysis receipt workspace input manifest hash is invalid"
            )
        if (
            analysis_workspace_manifest_sha256(self.workspace_output_files)
            != self.workspace_output_manifest_sha256
        ):
            raise ValueError(
                "analysis receipt workspace output manifest hash is invalid"
            )
        payload = self.model_dump(mode="json", exclude={"receipt_sha256"})
        if sha256_hex(canonical_json_bytes(payload)) != self.receipt_sha256:
            raise ValueError("analysis execution receipt hash is invalid")
        return self


class AnalysisExecutionResult(AnalysisContract):
    workspace_id: str = Field(min_length=1, max_length=128)
    workspace_scope: AnalysisWorkspaceScope
    session_id: int = Field(ge=1)
    execution_id: str = Field(min_length=1, max_length=128)
    status: AnalysisStatus
    command: str = Field(min_length=1, max_length=1024 * 1024)
    command_sha256: str = Field(pattern=_SHA256_PATTERN)
    request_sha256: str = Field(pattern=_SHA256_PATTERN)
    shell: str = Field(min_length=1, max_length=1024)
    workdir: str = Field(min_length=1, max_length=512)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataBinding, ...] = ()
    data_manifest_sha256: str = Field(pattern=_SHA256_PATTERN)
    stdout: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    stderr: AnalysisLogSnapshot = Field(default_factory=AnalysisLogSnapshot)
    values: tuple[AnalysisValue, ...] = ()
    value_errors: tuple[str, ...] = Field(
        default=(), exclude_if=lambda value: not value
    )
    artifacts: tuple[AnalysisArtifact, ...] = ()
    receipt: AnalysisExecutionReceipt | None = None
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = None
    error_code: AnalysisExecutionErrorCode | None = None
    error_message: str | None = Field(default=None, min_length=1)

    @property
    def terminal(self) -> bool:
        return self.status != "running"

    @model_validator(mode="after")
    def validate_result(self) -> AnalysisExecutionResult:
        validate_identifier(self.workspace_id, label="workspace_id")
        validate_identifier(self.execution_id, label="execution_id")
        if self.workspace_scope.workspace_id != self.workspace_id:
            raise ValueError("execution workspace scope identity is invalid")
        if sha256_hex(self.command.encode("utf-8")) != self.command_sha256:
            raise ValueError("execution command hash is invalid")
        if analysis_data_manifest_sha256(self.data_files) != self.data_manifest_sha256:
            raise ValueError("execution data manifest hash is invalid")
        if self.terminal:
            if (
                self.finished_at is None
                or self.duration_ms is None
                or self.exit_code is None
            ):
                raise ValueError("terminal execution requires completion fields")
        elif any(
            value is not None
            for value in (self.finished_at, self.duration_ms, self.exit_code)
        ):
            raise ValueError("running execution cannot include completion fields")
        if self.status == "succeeded":
            if (
                self.error_code is not None
                or self.error_message is not None
                or self.receipt is None
            ):
                raise ValueError("successful execution requires its receipt only")
            if self.receipt.execution_id != self.execution_id:
                raise ValueError("execution receipt identity is invalid")
            receipt_fields = {
                "workspace_scope": self.workspace_scope,
                "command": self.command,
                "command_sha256": self.command_sha256,
                "request_sha256": self.request_sha256,
                "shell": self.shell,
                "workdir": self.workdir,
                "tty": self.tty,
                "login": self.login,
                "data_files": self.data_files,
                "data_manifest_sha256": self.data_manifest_sha256,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "duration_ms": self.duration_ms,
                "exit_code": self.exit_code,
            }
            for field_name, expected in receipt_fields.items():
                if getattr(self.receipt, field_name) != expected:
                    raise ValueError(
                        f"execution receipt {field_name} does not match its result"
                    )
            published_output_sha256 = analysis_published_output_sha256(
                values=self.values,
                artifacts=self.artifacts,
            )
            if published_output_sha256 != self.receipt.published_output_sha256:
                raise ValueError(
                    "execution receipt structured output does not match its result"
                )
        elif self.status == "running":
            if (
                self.error_code is not None
                or self.error_message is not None
                or self.receipt is not None
            ):
                raise ValueError("running execution cannot publish receipt or error")
        else:
            if self.status == "cancelled" and self.error_code != "analysis_cancelled":
                raise ValueError("cancelled execution requires analysis_cancelled")
            if (
                self.status == "failed"
                and self.error_code not in ANALYSIS_FAILURE_ERROR_CODES
            ):
                raise ValueError("failed execution requires a canonical failure code")
            if self.values or self.artifacts or self.receipt is not None:
                raise ValueError("unsuccessful execution cannot publish outputs")
        return self


class AnalysisExecRequest(AnalysisContract):
    workspace_scope: AnalysisWorkspaceScope
    command: str = Field(min_length=1, max_length=1024 * 1024)
    shell: str = Field(default=DEFAULT_ANALYSIS_SHELL, min_length=1, max_length=1024)
    workdir: str = Field(default=".", min_length=1, max_length=512)
    tty: bool = False
    login: bool = False
    data_files: tuple[AnalysisDataFile, ...] = ()
    input_paths: dict[str, str] = Field(default_factory=dict)
    # Owned by tool preparation, never a model-selectable bypass. Generic file
    # analysis without canonical financial sources retains its execution proof.
    require_source_derivations: bool = False
    yield_time_ms: int = Field(default=10_000, ge=250, le=30_000)
    max_output_tokens: int = Field(
        default=DEFAULT_ANALYSIS_OUTPUT_TOKENS, ge=1, le=262_144
    )

    @model_validator(mode="after")
    def validate_request(self) -> AnalysisExecRequest:
        workdir = PurePosixPath(self.workdir)
        if workdir.is_absolute() or ".." in workdir.parts or "\\" in self.workdir:
            raise ValueError(
                "analysis workdir must stay inside its workspace directory"
            )
        paths = [item.relative_path for item in self.data_files]
        sources = [item.source_id for item in self.data_files]
        if len(paths) != len(set(paths)) or len(sources) != len(set(sources)):
            raise ValueError("analysis data paths and source IDs must be unique")
        for name, path in self.input_paths.items():
            if not re.fullmatch(ANALYSIS_VARIABLE_PATTERN, name) or len(name) > 96:
                raise ValueError("analysis input name must be an expression identifier")
            if path not in paths:
                raise ValueError(
                    "analysis input path must reference a supplied data file"
                )
        return self


class AnalysisWriteRequest(AnalysisContract):
    session_scope_id: str = Field(min_length=1, max_length=128)
    session_id: int = Field(ge=1)
    chars: str = Field(default="", max_length=1024 * 1024)
    yield_time_ms: int = Field(default=5_000, ge=250, le=300_000)
    max_output_tokens: int = Field(
        default=DEFAULT_ANALYSIS_OUTPUT_TOKENS, ge=1, le=262_144
    )
    terminate: bool = False

    @model_validator(mode="after")
    def validate_request(self) -> AnalysisWriteRequest:
        validate_identifier(self.session_scope_id, label="session_scope_id")
        if self.terminate and self.chars:
            raise ValueError("terminate cannot be combined with stdin characters")
        if not self.chars and not self.terminate and self.yield_time_ms < 5_000:
            raise ValueError("empty analysis polls require at least 5000 ms")
        return self


def analysis_request_hash(request: AnalysisExecRequest) -> str:
    payload = {
        "workspace_scope_sha256": request.workspace_scope.scope_sha256,
        "command_sha256": sha256_hex(request.command.encode("utf-8")),
        "shell": request.shell,
        "workdir": request.workdir,
        "tty": request.tty,
        "login": request.login,
        "data_files": [
            AnalysisDataBinding.from_data_file(item).model_dump(mode="json")
            for item in request.data_files
        ],
    }
    if request.input_paths:
        payload["input_paths"] = request.input_paths
    if request.require_source_derivations:
        payload["require_source_derivations"] = True
    return sha256_hex(canonical_json_bytes(payload))


def analysis_runtime_fingerprint(*, shell: str, runner_version: str) -> str:
    return sha256_hex(
        canonical_json_bytes({"shell": shell, "runner_version": runner_version})
    )


__all__ = [
    "ANALYSIS_DEPENDENCY_FAILURE_CODES",
    "ANALYSIS_FAILURE_ERROR_CODES",
    "ANALYSIS_REPAIRABLE_FAILURE_CODES",
    "AnalysisArtifact",
    "AnalysisArtifactRegistration",
    "AnalysisDataBinding",
    "AnalysisDataFile",
    "AnalysisExecRequest",
    "AnalysisExecutionErrorCode",
    "AnalysisExecutionPolicy",
    "AnalysisExecutionReceipt",
    "AnalysisExecutionResult",
    "AnalysisLogSnapshot",
    "AnalysisStatus",
    "AnalysisStructuredOutput",
    "AnalysisValue",
    "AnalysisWorkspaceScope",
    "AnalysisWriteRequest",
    "analysis_data_manifest_sha256",
    "analysis_published_output_sha256",
    "analysis_request_hash",
    "analysis_runtime_fingerprint",
    "analysis_session_scope_id",
    "sha256_hex",
]
