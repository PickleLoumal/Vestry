from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from vestry.onboarding.errors import InvalidStageDraftError
from vestry.orchestrator.ask_user_question import ASK_USER_QUESTION_TOOL_NAME
from vestry.orchestrator.onboarding_runtime import (
    ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_COMPLETE_TOOL_NAME,
    ONBOARDING_PROFILE_DRAFT_UPDATE_TOOL_NAME,
    ONBOARDING_STAGE_REVIEW_TOOL_NAME,
    ONBOARDING_STATE_READ_TOOL_NAME,
    complete_onboarding_for_runtime,
    make_onboarding_tool_defs,
    prepare_onboarding_turn_context,
    render_onboarding_system_prompt,
    replace_onboarding_draft_for_runtime,
    review_onboarding_stage_for_runtime,
)
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.model_routing import ModelSlot, resolve
from vestry.runtime.providers.contracts import ProviderName


@dataclass(frozen=True)
class _State:
    payload: dict[str, object]

    def to_dict(self) -> dict[str, object]:
        return dict(self.payload)


class _Facade:
    def __init__(self, current_step: str = "baseline") -> None:
        self.current_step = current_step
        self.replaced_draft: dict[str, object] | None = None

    async def get_state(self, owner_user_id: str) -> _State:
        assert owner_user_id == "user-1"
        return _State(
            {
                "status": "in_progress",
                "current_step": self.current_step,
                "session_id": "onboarding-session-1",
                "locale": "zh-Hans",
                "steps": [
                    {
                        "step": self.current_step,
                        "status": "draft",
                        "draft": {},
                        "version": 0,
                        "confirmed_entity_ids": [],
                    }
                ],
            }
        )

    async def replace_stage_draft(
        self,
        owner_user_id: str,
        step: str,
        draft: dict[str, object],
        expected_version: int,
    ) -> _State:
        assert owner_user_id == "user-1"
        assert step == self.current_step
        assert expected_version == 0
        self.replaced_draft = draft
        return await self.get_state(owner_user_id)


def _turn() -> TurnContextSnapshot:
    return TurnContextSnapshot.from_chat_stream(
        run_id="run-1",
        query="继续设置",
        session_id="onboarding-session-1",
        provider=ProviderName.XAI,
        provider_model=None,
        actor="auth-user-1",
        user_id="user-1",
        current_route="/onboarding",
    )


@pytest.mark.asyncio
async def test_business_stage_enables_draft_review_and_ask_question() -> None:
    prepared = await prepare_onboarding_turn_context(
        _turn(),
        facade_factory=lambda: _Facade("baseline"),
    )

    assert prepared.tool_pool_request().enabled_tool_names == frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            ONBOARDING_STATE_READ_TOOL_NAME,
            ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME,
            ONBOARDING_STAGE_REVIEW_TOOL_NAME,
        }
    )


@pytest.mark.asyncio
async def test_final_review_only_enables_one_completion_write() -> None:
    prepared = await prepare_onboarding_turn_context(
        _turn(),
        facade_factory=lambda: _Facade("review"),
    )

    assert prepared.tool_pool_request().enabled_tool_names == frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            ONBOARDING_STATE_READ_TOOL_NAME,
            ONBOARDING_COMPLETE_TOOL_NAME,
        }
    )


@pytest.mark.asyncio
async def test_prompt_encodes_fixed_stage_order_and_no_early_formal_writes() -> None:
    prepared = await prepare_onboarding_turn_context(
        _turn(),
        facade_factory=lambda: _Facade("accounts"),
    )
    prompt = render_onboarding_system_prompt(prepared)
    binding = resolve(ModelSlot.ONBOARDING)

    assert prompt is not None
    assert prepared.provider == binding.provider
    assert prepared.provider_model == binding.model
    assert prepared.provider_options == {
        "thinking": True,
        "reasoning_effort": "high",
    }
    assert "baseline → profile → accounts → categories → budget → review" in prompt
    assert "bank-displayed total exposure" in prompt
    assert "Never ask whether it is checking, savings, cash, or an e-wallet" in prompt
    assert "Visa, Mastercard, UnionPay, or Other" in prompt
    assert "always ask for the last four digits" in prompt
    assert "Do not ask about repayment behavior" in prompt
    assert "recurring subscriptions" in prompt
    assert "repeat-until-next stages" in prompt
    assert "A stage transition does not end the user turn" in prompt
    assert "present the complete dynamic review" in prompt
    assert "Asset loop first, then the Credit Card loop" in prompt
    assert "Never combine those phases into one prompt" in prompt
    assert "Do not ask the user for a balance date" in prompt
    assert "June 14 close with due day 8 means July 8" in prompt
    assert "never impose a universal 21-day minimum" in prompt
    assert "writes no formal object" in prompt
    assert "Never call Skill" in prompt


@pytest.mark.asyncio
async def test_profile_prompt_collects_chat_only_recommendation_inputs_in_order() -> (
    None
):
    prepared = await prepare_onboarding_turn_context(
        _turn(),
        facade_factory=lambda: _Facade("profile"),
    )
    prompt = render_onboarding_system_prompt(prepared)

    assert prompt is not None
    household = prompt.index("household responsibilities as a multi-select")
    assets = prompt.index("off-ledger assets as a multi-select")
    housing = prompt.index("housing status as a single-select")
    assert household < assets < housing
    assert "recommendation_inputs_version is 1" in prompt
    assert "project them into the live form" in prompt
    assert "Never infer student, retired, or family categories from age" in prompt


def test_runtime_definitions_include_six_stage_flow_tools() -> None:
    names = {definition.name for definition in make_onboarding_tool_defs()}

    assert ONBOARDING_STATE_READ_TOOL_NAME in names
    assert ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME in names
    assert ONBOARDING_STAGE_REVIEW_TOOL_NAME in names
    assert ONBOARDING_COMPLETE_TOOL_NAME in names


def test_baseline_tool_schema_requires_canonical_expense_tag_keys() -> None:
    definitions = {
        definition.name: definition for definition in make_onboarding_tool_defs()
    }
    schema = definitions[ONBOARDING_BASELINE_DRAFT_UPDATE_TOOL_NAME].input_schema
    tag_schema = schema["properties"]["draft"]["properties"]["expense_tag_percentages"]

    assert tag_schema["additionalProperties"] is False
    assert set(tag_schema["required"]) == {
        "Fixed Expenses",
        "Daily Expenses",
        "Unexpected Expenses",
    }
    assert set(tag_schema["properties"]) == set(tag_schema["required"])


@pytest.mark.asyncio
async def test_baseline_runtime_normalizes_localized_expense_tag_keys() -> None:
    facade = _Facade("baseline")
    draft = {
        "reporting_currency": "HKD",
        "preferred_name": "Jacky",
        "average_monthly_take_home_income": 25000,
        "average_monthly_all_in_expenses": 15000,
        "income_stability": "stable",
        "expense_tag_percentages": {"'固定'": 30, "'日常'": 50, "'意外'": 20},
    }

    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        await replace_onboarding_draft_for_runtime(
            step="baseline",
            arguments={"draft": draft, "expected_version": 0},
            facade_factory=lambda: facade,
        )

    assert facade.replaced_draft is not None
    assert facade.replaced_draft["expense_tag_percentages"] == {
        "Fixed Expenses": 30,
        "Daily Expenses": 50,
        "Unexpected Expenses": 20,
    }


def test_runtime_schemas_match_strict_profile_account_and_budget_contracts() -> None:
    definitions = {
        definition.name: definition for definition in make_onboarding_tool_defs()
    }
    profile = definitions[ONBOARDING_PROFILE_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    assert profile["properties"]["age_band"]["enum"] == [
        "under_25",
        "25_34",
        "35_44",
        "45_54",
        "55_64",
        "65_plus",
    ]
    assert profile["properties"]["employment_status"]["enum"] == [
        "employed",
        "self_employed",
        "freelance_contract",
        "student",
        "not_working",
        "retired",
    ]
    assert profile["properties"]["recommendation_inputs_version"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 1,
    }
    assert profile["properties"]["household_responsibilities"]["items"]["enum"] == [
        "dependent_children",
        "adult_dependents",
        "recurring_family_support",
        "pets",
    ]
    assert profile["properties"]["housing_status"]["enum"] == [
        "no_direct_cost",
        "rent",
        "own_with_mortgage",
        "own_outright",
        "other_shared",
    ]
    assert profile["properties"]["off_ledger_assets"]["items"]["enum"] == [
        "investment_portfolio",
        "income_property",
        "business_ownership",
        "retirement_pension",
    ]

    accounts = definitions[ONBOARDING_ACCOUNTS_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    cash = accounts["properties"]["cash_accounts"]["items"]
    card = accounts["properties"]["credit_cards"]["items"]
    assert cash["additionalProperties"] is False
    assert {"draft_id", "currency_code", "balance"} <= set(cash["properties"])
    assert "subtype" not in cash["properties"]
    assert "balance_as_of" not in cash["properties"]
    assert card["additionalProperties"] is False
    assert {
        "card_network",
        "card_last4",
        "bank_total_exposure",
        "credit_limit",
        "payment_due_day",
    } <= set(card["properties"])
    assert "repayment_behavior" not in card["properties"]
    assert {"card_network", "card_last4"} <= set(card["required"])
    subscription = accounts["properties"]["subscriptions"]["items"]
    assert {
        "name",
        "amount",
        "currency",
        "frequency",
        "billing_anchor_date",
        "account_draft_id",
    } <= set(subscription["required"])

    budget = definitions[ONBOARDING_BUDGET_DRAFT_UPDATE_TOOL_NAME].input_schema[
        "properties"
    ]["draft"]
    allocation = budget["properties"]["category_allocations"]["items"]
    assert allocation["additionalProperties"] is False
    assert set(allocation["properties"]) == {"category_draft_id", "amount"}

    categories = next(
        definition
        for definition in definitions.values()
        if definition.name == "onboarding_categories_draft_update"
    ).input_schema["properties"]["draft"]
    assert (
        "semantic_id" in categories["properties"]["categories"]["items"]["properties"]
    )


@pytest.mark.asyncio
async def test_profile_runtime_normalizes_recommendation_input_aliases() -> None:
    facade = _Facade("profile")
    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        result = await replace_onboarding_draft_for_runtime(
            step="profile",
            arguments={
                "draft": {
                    "age_band": "25-34",
                    "employment_status": "Employed",
                    "risk_posture": "balanced",
                    "primary_financial_goal": "Build an emergency fund",
                    "recommendation_inputs_version": 1,
                    "household_responsibilities": [
                        "children",
                        "Pets",
                        "children",
                    ],
                    "housing_status": "Own with mortgage",
                    "off_ledger_assets": ["investments", "Rental property"],
                },
                "expected_version": 0,
            },
            facade_factory=lambda: facade,
        )

    assert facade.replaced_draft is not None
    assert facade.replaced_draft["household_responsibilities"] == [
        "dependent_children",
        "pets",
    ]
    assert facade.replaced_draft["housing_status"] == "own_with_mortgage"
    assert facade.replaced_draft["off_ledger_assets"] == [
        "investment_portfolio",
        "income_property",
    ]
    assert result["review_readiness"]["ready"] is True


@pytest.mark.asyncio
async def test_runtime_partial_patch_preserves_existing_stage_fields() -> None:
    existing = {
        "reporting_currency": "USD",
        "preferred_name": "Jacky",
        "average_monthly_take_home_income": 5000,
        "average_monthly_all_in_expenses": 3500,
        "income_stability": "stable",
    }

    class _PatchFacade(_Facade):
        async def get_state(self, owner_user_id: str) -> _State:
            assert owner_user_id == "user-1"
            return _State(
                {
                    "status": "in_progress",
                    "current_step": "baseline",
                    "session_id": "onboarding-session-1",
                    "steps": [
                        {
                            "step": "baseline",
                            "status": "draft",
                            "draft": existing,
                            "version": 5,
                            "confirmed_entity_ids": [],
                        }
                    ],
                }
            )

        async def replace_stage_draft(
            self,
            owner_user_id: str,
            step: str,
            draft: dict[str, object],
            expected_version: int,
        ) -> _State:
            assert step == "baseline"
            assert expected_version == 5
            self.replaced_draft = draft
            return await self.get_state(owner_user_id)

    facade = _PatchFacade()
    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        result = await replace_onboarding_draft_for_runtime(
            step="baseline",
            arguments={
                "draft": {
                    "expense_tag_percentages": {
                        "Fixed Expenses": 30,
                        "Daily Expenses": 50,
                        "Unexpected Expenses": 20,
                    }
                },
                "expected_version": 5,
            },
            facade_factory=lambda: facade,
        )

    assert facade.replaced_draft == {
        **existing,
        "expense_tag_percentages": {
            "Fixed Expenses": 30,
            "Daily Expenses": 50,
            "Unexpected Expenses": 20,
        },
    }
    assert result["review_readiness"] == {"ready": True, "errors": []}


@pytest.mark.asyncio
async def test_account_patch_normalizes_aliases_but_never_invents_missing_facts() -> (
    None
):
    facade = _Facade("accounts")
    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        result = await replace_onboarding_draft_for_runtime(
            step="accounts",
            arguments={
                "draft": {
                    "cash_accounts": [
                        {
                            "name": "Chase checking",
                            "currency": "USD",
                            "balance": 8000,
                        }
                    ],
                    "has_credit_cards": True,
                    "credit_cards": [
                        {
                            "name": "HSBC credit card",
                            "network": "visa",
                            "currency": "USD",
                            "balance": -1000,
                            "limit": 5000,
                            "statement_day": 13,
                            "due_day": 8,
                        }
                    ],
                    "installments": [],
                    "has_subscriptions": False,
                    "subscriptions": [],
                },
                "expected_version": 0,
            },
            facade_factory=lambda: facade,
        )

    assert facade.replaced_draft is not None
    cash = facade.replaced_draft["cash_accounts"][0]
    card = facade.replaced_draft["credit_cards"][0]
    assert cash["currency_code"] == "USD"
    assert "balance_as_of" not in cash
    assert card["bank_total_exposure"] == 1000
    assert card["credit_limit"] == 5000
    assert card["payment_due_day"] == 8
    assert "card_last4" not in card
    assert result["review_readiness"]["ready"] is False
    error_locations = {
        tuple(error["loc"]) for error in result["review_readiness"]["errors"]
    }
    assert ("cash_accounts", 0, "balance_as_of") not in error_locations
    assert ("credit_cards", 0, "card_last4") in error_locations


@pytest.mark.asyncio
async def test_invalid_review_returns_actionable_validation_instead_of_tool_failure(
) -> None:
    class _InvalidReviewFacade(_Facade):
        async def review_stage(self, **_kwargs):
            raise InvalidStageDraftError(
                "Onboarding stage draft is incomplete or invalid",
                errors=[
                    {
                        "type": "missing",
                        "loc": ["card_last4"],
                        "msg": "Field required",
                        "input": {},
                    }
                ],
            )

    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        result = await review_onboarding_stage_for_runtime(
            arguments={
                "step": "accounts",
                "expected_version": 0,
                "user_confirmed_next": True,
            },
            facade_factory=lambda: _InvalidReviewFacade("accounts"),
        )

    assert result["kind"] == "onboarding_stage_review_validation"
    assert result["reviewed"] is False
    assert result["validation"]["code"] == "invalid_stage_draft"


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["accounts", "categories"])
async def test_repeatable_stage_cannot_advance_without_explicit_next(step: str) -> None:
    with (
        set_runtime_identity(
            user_id="user-1",
            session_id="onboarding-session-1",
            current_route="/onboarding",
        ),
        pytest.raises(ValueError, match="user explicitly chooses next"),
    ):
        await review_onboarding_stage_for_runtime(
            arguments={"step": step, "expected_version": 0},
            facade_factory=lambda: _Facade(step),
        )


@pytest.mark.asyncio
async def test_completion_uses_server_owned_versions_and_simple_permission_args() -> (
    None
):
    versions = {
        "baseline": 6,
        "profile": 3,
        "accounts": 3,
        "categories": 0,
        "budget": 4,
        "review": 0,
    }

    class _CompletionFacade:
        received_versions: dict[str, int] | None = None

        async def get_state(self, owner_user_id: str) -> _State:
            assert owner_user_id == "user-1"
            return _State(
                {
                    "status": "in_progress",
                    "current_step": "review",
                    "session_id": "onboarding-session-1",
                    "steps": [
                        {
                            "step": step,
                            "status": "reviewed" if step != "review" else "draft",
                            "draft": {},
                            "version": version,
                            "confirmed_entity_ids": [],
                        }
                        for step, version in versions.items()
                    ],
                }
            )

        async def complete(self, owner_user_id: str, stage_versions):
            assert owner_user_id == "user-1"
            self.received_versions = dict(stage_versions)
            return SimpleNamespace(
                entity_ids_by_type={},
                health_snapshot={"status": "ok"},
                idempotent_retry=False,
                state=await self.get_state(owner_user_id),
            )

    definition = next(
        item
        for item in make_onboarding_tool_defs()
        if item.name == ONBOARDING_COMPLETE_TOOL_NAME
    )
    assert definition.input_schema["required"] == ["summary"]
    assert "stage_versions" not in definition.input_schema["properties"]

    facade = _CompletionFacade()
    with set_runtime_identity(
        user_id="user-1",
        session_id="onboarding-session-1",
        current_route="/onboarding",
    ):
        result = await complete_onboarding_for_runtime(
            arguments={"summary": "Complete Jacky's financial setup."},
            facade_factory=lambda: facade,
        )

    assert facade.received_versions == versions
    assert result["kind"] == "onboarding_completion"
