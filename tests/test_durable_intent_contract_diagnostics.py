from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sentry_sdk.utils import event_from_exception

from vestry.attribution.compiler import AttributionContractError
from vestry.desktop.sentry import enrich_sentry_event
from vestry.runtime.durable_intent import IntentContractSnapshot, stable_payload_sha256
from vestry.runtime.loop.execution import _contract_snapshot_from_resume


def _contract():
    return IntentContractSnapshot.create(
        system_prompt="PRIVATE_SYSTEM_PROMPT",
        active_user_request="PRIVATE_AUTOMATION_INSTRUCTION\n",
        tool_snapshot_id="sha256:" + "1" * 64,
        provider="deepseek",
        provider_model="deepseek-v4-pro",
    )


def _context(contract, **changes):
    values = {
        "provider": contract.provider,
        "provider_model": contract.provider_model,
        "active_user_request": contract.active_user_request,
        **changes,
    }
    return SimpleNamespace(
        provider=SimpleNamespace(
            name=SimpleNamespace(value=values["provider"]),
            model=values["provider_model"],
        ),
        request=SimpleNamespace(query=values["active_user_request"]),
    )


def test_matching_contract_restores_exact_saved_prompt_and_request():
    contract = _contract()
    restored = _contract_snapshot_from_resume(
        context=_context(contract),
        intent_payload={"contract_snapshot": contract.model_dump(mode="json")},
        tool_snapshot_id=contract.tool_snapshot_id,
    )
    assert restored == contract
    assert restored.active_user_request.endswith("\n")


@pytest.mark.parametrize(
    "field,current",
    [
        ("provider", "openai"),
        ("provider_model", "deepseek-flash"),
        ("tool_snapshot_id", "sha256:" + "2" * 64),
        ("active_user_request", "CHANGED_PRIVATE_INSTRUCTION"),
    ],
)
def test_contract_mismatch_rejects_resume_and_survives_sentry_enrichment(
    monkeypatch, field, current
):
    monkeypatch.setattr(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled", lambda: True
    )
    contract = _contract()
    with pytest.raises(AttributionContractError) as caught:
        _contract_snapshot_from_resume(
            context=_context(contract, **{field: current}),
            intent_payload={"contract_snapshot": contract.model_dump(mode="json")},
            tool_snapshot_id=(
                current if field == "tool_snapshot_id" else contract.tool_snapshot_id
            ),
        )
    event, hint = event_from_exception(caught.value)
    enriched = enrich_sentry_event(event, hint)
    details = enriched["contexts"]["exception_details"]["exceptions"][0]
    diagnostic = json.loads(details["notes"][0])["durable_intent_contract_mismatch"]
    saved = getattr(contract, field)
    if field == "active_user_request":
        field += "_sha256"
        saved, current = stable_payload_sha256(saved), stable_payload_sha256(current)
    assert diagnostic == {field: {"saved": saved, "current": current}}
    notes = json.dumps(details["notes"])
    assert "PRIVATE_" not in notes
    assert str(caught.value) == (
        "Durable intent contract no longer matches provider, model, tool "
        "snapshot, and active request"
    )
