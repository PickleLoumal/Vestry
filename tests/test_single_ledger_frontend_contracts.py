from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

TRANSACTIONS_PAGE = ROOT / "frontend/src/pages/TransactionsPage/index.tsx"
TRANSACTION_LIST = ROOT / "frontend/src/components/transactions/TransactionList.tsx"
TRANSACTION_CARD = ROOT / "frontend/src/components/transactions/TransactionCard.tsx"
QUICK_ADD_FORM = ROOT / "frontend/src/components/transactions/QuickAddForm.tsx"
TRANSACTION_API = ROOT / "frontend/src/components/transactions/api.ts"
TRANSACTION_TYPES = ROOT / "frontend/src/components/transactions/types.ts"
AI_PARSE_INPUT = ROOT / "frontend/src/components/transactions/AiParseInput.tsx"
LEDGER_SETTINGS_PAGE = ROOT / "frontend/src/pages/LedgerSettingsPage/index.tsx"

SUBSCRIPTIONS_PAGE = ROOT / "frontend/src/pages/SubscriptionsPage/index.tsx"
SUBSCRIPTION_FORM = ROOT / "frontend/src/components/subscriptions/SubscriptionForm.tsx"
SUBSCRIPTION_API = ROOT / "frontend/src/components/subscriptions/api.ts"

QUANT_ROUTER = ROOT / "vestry/presentation/routers/financial.py"
QUANT_SCHEMA = ROOT / "vestry/presentation/schemas/financial.py"
TRANSACTION_PARSE_SERVICE = ROOT / "vestry/application/services/transaction_parse.py"
CLI_REPL = ROOT / "vestry/cli/repl.py"
CLI_TUI_APP = ROOT / "vestry/cli/tui/app.py"

GENERATED_QUANT_REQUEST = (
    ROOT / "frontend/src/shared/api/generated/model/financialReportRequest.ts"
)
GENERATED_TX_LIST_PARAMS = (
    ROOT / "frontend/src/shared/api/generated/model/listTransactionsTransactionsListGetParams.ts"
)
GENERATED_TX_RESPONSE = (
    ROOT / "frontend/src/shared/api/generated/model/transactionResponse.ts"
)
GENERATED_TX_CREATE_REQUEST = (
    ROOT / "frontend/src/shared/api/generated/model/transactionCreateRequest.ts"
)
GENERATED_TX_UPDATE_REQUEST = (
    ROOT / "frontend/src/shared/api/generated/model/transactionUpdateRequest.ts"
)
GENERATED_TX_PARSE_RESPONSE = (
    ROOT / "frontend/src/shared/api/generated/model/transactionParseResponse.ts"
)
GENERATED_CATEGORY_RESPONSE = (
    ROOT / "frontend/src/shared/api/generated/model/categoryResponse.ts"
)
GENERATED_SUBSCRIPTION_PARAMS = (
    ROOT / "frontend/src/shared/api/generated/model/listSubscriptionsSubscriptionsGetParams.ts"
)
GENERATED_SUBSCRIPTION_CREATE_REQUEST = (
    ROOT / "frontend/src/shared/api/generated/model/subscriptionCreateRequest.ts"
)
GENERATED_SUBSCRIPTION_UPDATE_REQUEST = (
    ROOT / "frontend/src/shared/api/generated/model/subscriptionUpdateRequest.ts"
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _export_openapi() -> dict:
    script = ROOT / "scripts/export_openapi_clean.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def _resolve_schema(openapi: dict, schema: dict) -> dict:
    current = schema
    while "$ref" in current:
        ref = current["$ref"]
        assert ref.startswith("#/components/schemas/")
        name = ref.split("/")[-1]
        current = openapi["components"]["schemas"][name]
    return current


def _request_body_schema(openapi: dict, path: str, method: str) -> dict:
    request_body = openapi["paths"][path][method]["requestBody"]
    schema = request_body["content"]["application/json"]["schema"]
    return _resolve_schema(openapi, schema)


def test_openapi_omits_ledger_scope_from_quant_transactions_and_subscriptions() -> None:
    openapi = _export_openapi()

    quant_request = _request_body_schema(openapi, "/financial/report", "post")
    assert "ledger_id" not in quant_request.get("properties", {})

    tx_list_parameters = openapi["paths"]["/transactions/list"]["get"].get("parameters", [])
    assert all(param["name"] != "ledger_id" for param in tx_list_parameters)
    assert any(param["name"] == "tag" for param in tx_list_parameters)

    assert "/transactions/summary" in openapi["paths"]
    assert "/transactions/category-breakdown" in openapi["paths"]

    tx_create_request = _request_body_schema(openapi, "/transactions", "post")
    assert "ledger_id" not in tx_create_request.get("properties", {})

    subscriptions_get_parameters = openapi["paths"]["/subscriptions"]["get"].get(
        "parameters", []
    )
    assert all(param["name"] != "ledger_id" for param in subscriptions_get_parameters)

    subscription_patch_parameters = openapi["paths"]["/subscriptions/{subscription_id}"][
        "patch"
    ].get("parameters", [])
    assert all(param["name"] != "ledger_id" for param in subscription_patch_parameters)


def test_backend_sources_no_longer_expose_ledger_scope_for_quant_and_parse() -> None:
    assert "ledger_id=body.ledger_id" not in _read(QUANT_ROUTER)
    assert "ledger_id: str | None" not in _read(QUANT_SCHEMA)
    assert "ledger_id: str | None = None" not in _read(TRANSACTION_PARSE_SERVICE)


def test_transaction_frontend_no_longer_uses_ledger_ui_or_params() -> None:
    transactions_page = _read(TRANSACTIONS_PAGE)
    assert "activeLedgerId" not in transactions_page
    assert "TAG_VIEW_OPTIONS" not in transactions_page
    assert "activeTag" in transactions_page

    transaction_list = _read(TRANSACTION_LIST)
    assert "activeTag" in transaction_list
    assert "onTagChange" in transaction_list
    assert "useTransactionSummary" in transaction_list
    assert "Category Spend" not in transaction_list
    assert "useListLedgersLedgersGet" not in transaction_list
    assert "onLedgerChange" not in transaction_list
    assert "ledgerNameMap" not in transaction_list

    transaction_card = _read(TRANSACTION_CARD)
    assert "category_path" in transaction_card
    assert "splitCategoryPath" in transaction_card
    assert "getCategoryIcon" in transaction_card

    quick_add_form = _read(QUICK_ADD_FORM)
    assert "useListLedgersLedgersGet" not in quick_add_form
    assert "activeLedgerId" not in quick_add_form
    assert ">Ledger<" not in quick_add_form
    assert "category_id:" in quick_add_form
    assert "category_name:" not in quick_add_form
    assert "setCategoryId" in quick_add_form
    assert "value={categoryId}" in quick_add_form
    assert "cat.full_path" in quick_add_form
    assert "cat.is_leaf" in quick_add_form
    assert "parentCategories.map((cat) => {" in quick_add_form
    assert "subcategoryOptions.map((cat) => (" in quick_add_form
    assert "activeParentCategoryId" in quick_add_form
    assert "getCategoryIcon" in quick_add_form
    assert "Subcategory" in quick_add_form
    assert "selectedTag" in quick_add_form
    assert "TAG_OPTIONS" in quick_add_form
    assert "formTag" in quick_add_form
    assert "value={formTag}" in quick_add_form
    assert "TAG_OPTIONS.map((tag) => (" in quick_add_form
    assert "selectedTag={formTag}" in quick_add_form
    assert "Tag view:" not in quick_add_form
    assert "tags" in quick_add_form

    transaction_api = _read(TRANSACTION_API)
    assert "ledger_id" not in transaction_api
    assert "ledgerId" not in transaction_api
    assert "useTransactionSummary" in transaction_api
    assert "useTransactionCategoryBreakdown" in transaction_api
    assert "tag" in transaction_api

    assert "ledgerId" not in _read(AI_PARSE_INPUT)
    assert "selectedTag" in _read(AI_PARSE_INPUT)
    assert "category_id:" in _read(AI_PARSE_INPUT)
    assert "category_name:" not in _read(AI_PARSE_INPUT)
    assert "category_path" in _read(AI_PARSE_INPUT)

    transaction_types = _read(TRANSACTION_TYPES)
    assert "ledger_id" not in transaction_types
    assert "tags" in transaction_types
    assert "full_path" in transaction_types
    assert "is_leaf" in transaction_types
    assert "category_id?: string | null" in transaction_types
    assert "category_path?: string | null" in transaction_types
    assert "category_name?: string | null" in transaction_types


def test_subscription_frontend_no_longer_uses_ledger_selection_or_params() -> None:
    subscriptions_page = _read(SUBSCRIPTIONS_PAGE)
    assert "useListLedgersLedgersGet" not in subscriptions_page
    assert "selectedLedgerId" not in subscriptions_page
    assert "ledger_id" not in subscriptions_page

    subscription_form = _read(SUBSCRIPTION_FORM)
    assert "defaultLedgerId" not in subscription_form
    assert "ledger_id" not in subscription_form
    assert ">Ledger<" not in subscription_form

    subscription_api = _read(SUBSCRIPTION_API)
    assert "ledgerId" not in subscription_api
    assert "ledger_id" not in subscription_api


def test_settings_page_and_cli_do_not_keep_multi_ledger_runtime_paths() -> None:
    ledger_settings_page = _read(LEDGER_SETTINGS_PAGE)
    assert "selectedLedgerId" not in ledger_settings_page
    assert "当前账本" not in ledger_settings_page
    assert "ledger_id:" not in ledger_settings_page
    assert "const canonicalLedger = ledgers[0] ?? null" not in ledger_settings_page

    assert "parse(clean_text, ledger_id=" not in _read(CLI_REPL)
    assert "parse(text, ledger_id=" not in _read(CLI_TUI_APP)


def test_generated_frontend_contracts_drop_ledger_scope_for_active_flows() -> None:
    assert "ledger_id" not in _read(GENERATED_QUANT_REQUEST)
    assert "ledger_id" not in _read(GENERATED_TX_LIST_PARAMS)
    assert "ledger_id" not in _read(GENERATED_TX_RESPONSE)
    assert "category_id" in _read(GENERATED_TX_RESPONSE)
    assert "category_name" in _read(GENERATED_TX_RESPONSE)
    assert "category_path" in _read(GENERATED_TX_RESPONSE)
    assert "category_name" not in _read(GENERATED_TX_CREATE_REQUEST)
    assert "category_id" in _read(GENERATED_TX_CREATE_REQUEST)
    assert "category_name" not in _read(GENERATED_TX_UPDATE_REQUEST)
    assert "category_id" in _read(GENERATED_TX_UPDATE_REQUEST)
    assert "category_id" in _read(GENERATED_TX_PARSE_RESPONSE)
    assert "category_path" in _read(GENERATED_TX_PARSE_RESPONSE)
    assert "full_path" in _read(GENERATED_CATEGORY_RESPONSE)
    assert "depth" in _read(GENERATED_CATEGORY_RESPONSE)
    assert "is_leaf" in _read(GENERATED_CATEGORY_RESPONSE)
    assert "ledger_id" not in _read(GENERATED_SUBSCRIPTION_PARAMS)
    assert "ledger_id" not in _read(GENERATED_SUBSCRIPTION_CREATE_REQUEST)
    assert "ledger_id" not in _read(GENERATED_SUBSCRIPTION_UPDATE_REQUEST)
