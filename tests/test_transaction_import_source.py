from unittest.mock import AsyncMock

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.transaction_import_source import (
    TransactionImportSource,
    import_write_payload,
)
from vestry.application.services.transaction_write import LedgerTransactionModule


def test_source_identity_is_stable_scoped_and_not_a_reserved_domain():
    source = TransactionImportSource(provider="wechat", external_id=" occurrence-1 ")
    assert source.external_id == "occurrence-1"
    assert source.idempotency_key("account-a") != source.idempotency_key("account-b")
    a = import_write_payload(
        {"source_account_id": "account-a", "import_source": source.model_dump()}
    )
    b = import_write_payload(
        {"source_account_id": "account-a", "import_source": source.model_dump()}
    )
    assert a == b
    assert a["source_type"] == "csv:wechat"
    assert a["source_occurrence_id"] == "occurrence-1"
    with pytest.raises(ValueError, match="domain-managed"):
        import_write_payload(
            {
                "source_account_id": "account-a",
                "source_type": "goal",
                "import_source": source.model_dump(),
            }
        )


def test_merged_transfer_keeps_both_source_occurrences():
    payload = import_write_payload(
        {
            "type": "transfer",
            "source_account_id": "source-account",
            "destination_account_id": "destination-account",
            "import_source": {
                "provider": "bank",
                "external_id": "outgoing-id",
                "destination_external_id": " incoming-id ",
            },
        }
    )
    assert payload["source_occurrence_id"] == "outgoing-id"
    assert payload["destination_source_occurrence_id"] == "incoming-id"
    with pytest.raises(ValueError, match="transfer destination"):
        import_write_payload(
            {
                "type": "expense",
                "source_account_id": "source-account",
                "import_source": {
                    "provider": "bank",
                    "external_id": "outgoing-id",
                    "destination_external_id": "incoming-id",
                },
            }
        )


@pytest.mark.parametrize(
    "kind,entry_kind", [("income", "income"), ("expense", "adjustment")]
)
def test_balance_adjustment_preserves_posting_direction_and_exclusions(
    kind, entry_kind
):
    payload = import_write_payload(
        {
            "type": kind,
            "source_account_id": "account-a",
            "amount": "12",
            "import_source": {
                "provider": "cookie",
                "external_id": "balance-1",
                "record_kind": "balance_adjustment",
            },
        }
    )
    assert payload["entry_kind"] == entry_kind
    assert payload["exclude_from_budget"] and payload["exclude_from_ei"]
    assert payload["category_id"] is None


@pytest.mark.asyncio
async def test_import_enters_existing_idempotent_module_without_parallel_writer():
    module = LedgerTransactionModule(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    module._create_transaction_idempotently = AsyncMock(return_value={"success": True})
    session = object()
    await module.create(
        {
            "source_account_id": "account-a",
            "import_source": {"provider": "wechat", "external_id": "occurrence-1"},
        },
        session=session,
        ledger_id="ledger",
    )
    call = module._create_transaction_idempotently.call_args.kwargs
    assert call["session"] is session
    assert call["payload"]["source_type"] == "csv:wechat"
    assert call["payload"]["idempotency_key"].startswith("import:")
