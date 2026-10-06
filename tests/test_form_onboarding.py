from __future__ import annotations

from typing import Any

import pytest

from vestry.onboarding.drafts import OnboardingDraft, validate_onboarding_draft
from vestry.onboarding.errors import InvalidStageDraftError
from vestry.onboarding.models import OnboardingStatus, OnboardingStep
from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import CsvOnboardingImport, OnboardingService


def valid_draft(*, source: str = "manual") -> dict[str, Any]:
    draft: dict[str, Any] = {
        "source": source,
        "preferred_name": "Ada",
        "reporting_currency": "hkd",
        "average_monthly_take_home_income": "50000",
        "average_monthly_all_in_expenses": "28000",
        "income_stability": "stable",
        "accounts": [],
        "categories": [],
        "csv_import_session_id": None,
    }
    if source == "manual":
        draft["accounts"] = [
            {
                "name": "Daily account",
                "account_type": "asset",
                "currency_code": "HKD",
                "opening_balance": "12000",
            }
        ]
        draft["categories"] = [
            {
                "name": "Living",
                "category_type": "expense",
                "children": [
                    {"name": "Food", "category_type": "expense", "children": []}
                ],
            }
        ]
    else:
        draft["csv_import_session_id"] = "a08bfac6-0a03-402b-954a-c9281bb4d917"
    return draft


class RecordingApplier:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def apply(self, **kwargs: Any) -> dict[str, list[str]]:
        self.calls.append(kwargs)
        csv_ids = kwargs["csv_entity_ids_by_type"]
        return csv_ids or {"accounts": ["account-1"], "categories": ["category-1"]}


def test_validate_onboarding_draft_normalizes_product_values() -> None:
    draft = validate_onboarding_draft(valid_draft())

    assert isinstance(draft, OnboardingDraft)
    assert draft.reporting_currency == "HKD"
    assert draft.accounts[0].currency_code == "HKD"


def test_manual_completion_requires_accounts_and_categories() -> None:
    raw = valid_draft()
    raw["accounts"] = []

    with pytest.raises(InvalidStageDraftError):
        validate_onboarding_draft(raw)


@pytest.mark.asyncio
async def test_unfinished_account_drafts_are_retained_without_applying_them() -> None:
    repository = InMemoryOnboardingRepository()
    applier = RecordingApplier()
    service = OnboardingService(repository=repository, applier=applier)
    state = await service.start("owner-drafted")
    raw = valid_draft()
    raw["manual_account_drafts"] = [{"id": "unfinished", "form": {"cardLast4": "56"}}]
    state = await service.replace_draft(
        "owner-drafted",
        current_step=OnboardingStep.REVIEW,
        draft=raw,
        expected_version=state.version,
    )

    assert state.draft["manual_account_drafts"] == raw["manual_account_drafts"]
    result = await service.complete("owner-drafted", expected_version=state.version)
    assert result.state.status == OnboardingStatus.COMPLETED
    assert [account.name for account in applier.calls[0]["draft"].accounts] == [
        "Daily account"
    ]


@pytest.mark.asyncio
async def test_manual_onboarding_is_saved_and_completed_once() -> None:
    repository = InMemoryOnboardingRepository()
    applier = RecordingApplier()
    service = OnboardingService(repository=repository, applier=applier)
    state = await service.start("owner-1")
    state = await service.replace_draft(
        "owner-1",
        current_step=OnboardingStep.REVIEW,
        draft=valid_draft(),
        expected_version=state.version,
    )

    result = await service.complete("owner-1", expected_version=state.version)
    retry = await service.complete("owner-1", expected_version=state.version)

    assert result.state.status == OnboardingStatus.COMPLETED
    assert result.entity_ids_by_type["accounts"] == ["account-1"]
    assert retry.idempotent_retry is True
    assert len(applier.calls) == 1


@pytest.mark.asyncio
async def test_csv_completion_uses_only_server_verified_entities() -> None:
    repository = InMemoryOnboardingRepository()
    applier = RecordingApplier()
    service = OnboardingService(repository=repository, applier=applier)
    state = await service.start("owner-2")
    state = await service.replace_draft(
        "owner-2",
        current_step=OnboardingStep.REVIEW,
        draft=valid_draft(source="csv"),
        expected_version=state.version,
    )
    verified = CsvOnboardingImport(
        session_id="a08bfac6-0a03-402b-954a-c9281bb4d917",
        accounts_confirmed=True,
        categories_confirmed=True,
        account_ids=["csv-account"],
        category_ids=["csv-category"],
    )

    result = await service.complete(
        "owner-2", expected_version=state.version, csv_import=verified
    )

    assert result.entity_ids_by_type == {
        "accounts": ["csv-account"],
        "categories": ["csv-category"],
    }


@pytest.mark.asyncio
async def test_csv_completion_rejects_unconfirmed_import() -> None:
    repository = InMemoryOnboardingRepository()
    service = OnboardingService(repository=repository, applier=RecordingApplier())
    state = await service.start("owner-3")
    state = await service.replace_draft(
        "owner-3",
        current_step=OnboardingStep.REVIEW,
        draft=valid_draft(source="csv"),
        expected_version=state.version,
    )

    with pytest.raises(InvalidStageDraftError):
        await service.complete("owner-3", expected_version=state.version)
