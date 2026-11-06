"""Proposals reuse an owned read snapshot, including after runtime restoration."""

from dataclasses import replace

import pytest

from tests.support.vql_database import relational_session
from tests.support.vql_publication import NativeRuntime
from tests.test_vql_proposal_commands import _payment_options_result
from vestry.application.services.vql import build_catalog
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import ToolInputRepairError
from vestry.orchestrator.vql_runtime import resolve_vql_command_source
from vestry.vql.catalog import Catalog
from vestry.vql.engine import DomainQueryEngine


@pytest.mark.asyncio
async def test_bound_read_retains_private_controls_after_restore_without_rereading():
    source = _payment_options_result()
    calls = 0

    async def read(_):
        nonlocal calls
        calls += 1
        return source

    relation = build_catalog(None).resolve("account", "payment_options")
    runtime = NativeRuntime(
        engine=DomainQueryEngine(
            Catalog([replace(relation, execute=read, extractors=())]),
            session_scope=relational_session,
        )
    )
    publication = await runtime.query(
        {
            "queries": [
                {
                    "name": "payment",
                    "domain": "account",
                    "view": "payment_options",
                    "parameters": {
                        k: v
                        for k, v in source["query_scope"].items()
                        if k in relation.parameters.model_fields
                    },
                }
            ]
        }
    )
    table = publication.result["items"]["payment"]
    assert "scope_fingerprint" not in table["rows"][0]
    restored = NativeRuntime(run=AttributionRun.from_snapshot(runtime.run.freeze()))
    restored.proofs = runtime.proofs
    bound, proof = await resolve_vql_command_source(
        table["result_id"], ("account", "payment_options"), restored.context
    )
    from vestry.application.services.ledger_read_contract import (
        LedgerCreditCardPaymentOptionsReadResponse,
    )

    assert LedgerCreditCardPaymentOptionsReadResponse.model_validate(
        bound
    ) == LedgerCreditCardPaymentOptionsReadResponse.model_validate(source)
    assert proof is not None
    assert calls == 1
    with pytest.raises(ToolInputRepairError, match=r"budget\.definition"):
        await resolve_vql_command_source(
            table["result_id"], ("budget", "definition"), restored.context
        )
    with pytest.raises(ToolInputRepairError, match="Unknown owned VQL result_id"):
        await resolve_vql_command_source(
            table["result_id"], ("account", "payment_options"), NativeRuntime().context
        )
