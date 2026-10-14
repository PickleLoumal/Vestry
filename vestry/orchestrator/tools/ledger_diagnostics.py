"""A compact diagnosis surface over the ordinary analysis/proposal runtime."""

from vestry.agents.ledger.evidence import _add_currency_evidence, _add_scalar_evidence
from vestry.application.services.ledger_history_action import (
    LedgerHistoryReadRequest,
    LedgerHistoryReadResult,
    read_ledger_history,
)
from vestry.attribution.tool_evidence import materialize_observations
from vestry.orchestrator.tool_contract import (
    ToolCatalogSpec,
    ToolDef,
    ToolDisplaySpec,
    ToolEvidenceSpec,
    ToolResultSnapshotPolicy,
    ToolResultSpec,
)
from vestry.orchestrator.tool_runtime_context import get_active_tool_invocation_context
from vestry.orchestrator.tools.model_projection import (
    _locator_index,
    _materialized_evidence,
)


def extract_diagnostic_evidence(output):
    rows = []
    for key, value in output["summary"].items():
        if isinstance(value, int):
            _add_scalar_evidence(
                rows,
                label=key,
                value=value,
                display_value=str(value),
                unit="count",
                locator=f"summary.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of scoped canonical snapshot records",
                group="ledger_diagnostics",
            )
    for i, month in enumerate(output["monthly_coverage"]):
        for key in ("transaction_count", "import_count"):
            _add_scalar_evidence(
                rows,
                label=f"{month['period']} {key}",
                value=month[key],
                display_value=str(month[key]),
                unit="count",
                locator=f"monthly_coverage.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count by business month",
                group="ledger_diagnostics",
            )
    preview = output.get("preview") or {}
    for phase in ("monthly_before", "monthly_after"):
        for i, month in enumerate(preview.get(phase, [])):
            _add_currency_evidence(
                rows,
                label=f"{month['as_of']} {phase} net worth",
                value=month["net_worth"],
                currency=month["reporting_currency"],
                locator=f"preview.{phase}.{i}.net_worth",
                api_endpoint="ledger/diagnostics",
                calculation_method="Canonical position series in rollback-only repair rehearsal",
                group="ledger_diagnostics",
                temporal_scope=month["as_of"],
                metadata={
                    "metric_type": "net_worth",
                    "basis": "reconstructed"
                    if phase == "monthly_after"
                    else "recorded",
                },
            )
    for i, account in enumerate(
        (output.get("repair_candidate") or {}).get("accounts", [])
    ):
        for key in ("import_delta", "compensation_delta"):
            _add_currency_evidence(
                rows,
                label=f"{account['account_name']} {key}",
                value=account[key],
                currency=account["currency"],
                locator=f"repair_candidate.accounts.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Exact native posting sum",
                group="ledger_diagnostics",
                entity_scope=f"account:{account['account_id']}",
            )
        for key in ("import_count", "compensation_count"):
            _add_scalar_evidence(
                rows,
                label=f"{account['account_name']} {key}",
                value=account[key],
                display_value=str(account[key]),
                unit="count",
                locator=f"repair_candidate.accounts.{i}.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of paired candidate records",
                group="ledger_diagnostics",
            )
    for key in ("voided_transaction_count", "account_count"):
        value = preview.get("verification", {}).get(key)
        if value is not None:
            _add_scalar_evidence(
                rows,
                label=key,
                value=value,
                display_value=str(value),
                unit="count",
                locator=f"preview.verification.{key}",
                api_endpoint="ledger/diagnostics",
                calculation_method="Count of verified replay effects",
                group="ledger_diagnostics",
            )
    return materialize_observations(rows)


def project_diagnostics(output):
    # Scope and interpretation are shared at the enclosing table; keep only
    # the source reference and authored value in each repeated cell.
    locators = {
        path: {key: cell[key] for key in ("ref", "value_marker") if key in cell}
        for path, cell in _locator_index(_materialized_evidence(output)).items()
    }
    preview = output.get("preview") or {}
    candidate = output.get("repair_candidate")
    return {
        "summary": {
            k: locators.get(f"summary.{k}", v) for k, v in output["summary"].items()
        },
        "source_revision": output["source_revision"],
        "query_scope": output["query_scope"],
        "preview_ref": output.get("preview_ref"),
        "repair_candidate": (
            {
                **{
                    k: v
                    for k, v in candidate.items()
                    if k not in {"transaction_ids", "accounts"}
                },
                "accounts": [
                    {
                        k: locators.get(f"repair_candidate.accounts.{i}.{k}", v)
                        for k, v in a.items()
                    }
                    for i, a in enumerate(candidate["accounts"])
                ],
            }
            if candidate
            else None
        ),
        "monthly_measure": {
            "metric": "net_worth",
            "basis": "reconstructed",
            "currency": (preview.get("monthly_after") or [{}])[-1].get(
                "reporting_currency"
            ),
            "calculation": "Canonical position series under the reviewed repair; not bank-certified",
        },
        "monthly": [
            {
                "as_of": m["as_of"],
                "net_worth": locators.get(f"preview.monthly_after.{i}.net_worth"),
                "availability": (m.get("coverage") or {}).get("availability"),
            }
            for i, m in enumerate(preview.get("monthly_after", []))
        ],
        "verification": {
            k: locators.get(f"preview.verification.{k}", v)
            for k, v in preview.get("verification", {}).items()
            if k != "account_opening_audit"
        },
        "assumptions": preview.get("assumptions"),
        "instruction": "Full records are retained in this source result for analysis_exec selection=result. Reuse preview_ref with propose_ledger_history_repair; approval is required to change the ledger.",
    }


def make_ledger_diagnostics_tool(market_data_provider):
    async def handler(arguments, *, session_id=None, actor=None, **_kwargs):
        context = get_active_tool_invocation_context()
        if context:
            actor = context.actor_id or context.user_id
            session_id = context.session_id
        if not actor or not session_id:
            raise ValueError("Ledger diagnosis requires an authenticated session")
        return await read_ledger_history(
            LedgerHistoryReadRequest.model_validate(arguments),
            owner=actor,
            session_id=session_id,
            market_data_provider=market_data_provider,
        )

    return ToolDef(
        name="ledger_diagnostics_read",
        input_schema=LedgerHistoryReadRequest.model_json_schema(),
        handler=handler,
        description_builder=(
            "Diagnose incorrect historical balances, missing history, late imports and reconciliation. "
            "One scoped snapshot includes archived accounts, opening anchors, posting revisions, source identities and FX. "
            "Set coverage_start to rehearse a current-balance-preserving history reconstruction and obtain all monthly "
            "net worth values and one preview_ref; no financial changes commit. Exact-net-matched compensations are "
            "review candidates, not proven duplicates. Does not certify bank balances or completeness. "
            "Use this instead of per-account/month query loops for a historical integrity investigation."
        ),
        catalog=ToolCatalogSpec(
            namespace="ledger",
            exposure="searchable",
            contract_version="1",
            permission_class="read",
        ),
        results=ToolResultSpec(
            output_schema=LedgerHistoryReadResult.model_json_schema(),
            validate_output=lambda x: LedgerHistoryReadResult.model_validate(
                x
            ).model_dump(mode="json"),
            model_projector=project_diagnostics,
            snapshot_policy=ToolResultSnapshotPolicy.REQUIRED,
        ),
        evidence=ToolEvidenceSpec(
            extractors=(extract_diagnostic_evidence,),
            default_summary="Ledger history diagnosis",
        ),
        display=ToolDisplaySpec(
            user_facing_name="Inspect ledger history",
            group="ledger",
            capability_kind="analysis",
            result_kind="table",
        ),
    )
