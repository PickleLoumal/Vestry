"""Runtime skills that own installment / subscription intake contracts."""

from __future__ import annotations

from vestry.runtime.skills.registry import SkillRegistry


def test_installment_plans_skill_owns_intake_contract() -> None:
    from tests.test_tools_registry_golden import _build_registry

    skills = SkillRegistry.default()
    manifest = skills.get("installment-plans")
    assert manifest is not None
    assert manifest.enabled_by_default is True
    assert manifest.priority >= 90

    tool_names = {tool.name for tool in _build_registry().tool_defs}
    assert set(manifest.allowed_tools) <= tool_names
    assert {
        "Skill",
        "ask_user_question",
        "propose_installment",
    } <= set(manifest.allowed_tools)

    body = skills.load_body("installment-plans")
    assert body is not None
    assert "statement-level conversion" in body
    assert "`conversion_context.statement_amount`" in body
    assert "cannot replace the amount" in body
    assert "3 / 6 / 12 / 24" in body
    assert "manual plan creation" in body
    assert "conversion_context" in body
    assert "every missing installment intake field" in body
    assert "For `name`, offer 2-4 sensible title suggestions" in body
    assert "Never ask any missing installment field in a plain-text chat reply" in body
    assert "including a supposedly free-form `name`" in body
    assert "carry forward every previously confirmed installment field" in body
    assert "Do not ask the user to reconfirm account/category/frequency" in body
    assert "`amount_basis`" in body
    assert "`repayment_total`" in body
    assert "`principal_total`" in body
    assert "`principal_per_period`" in body
    assert "`fee_basis` chooses exactly one fee source of truth" in body
    assert "installments_total" in body
    assert "`regular_payment_amount` is optional" in body
    assert "Do not ask the user for `next_due_date`" in body
    assert "`exclude_from_budget=true`" in body
    assert "independent background scheduler" in body
    assert (
        "Never default `currency`, `frequency`, `start_date`, `category_id`, or `tags`"
        in body
    )
    assert "do not summarize or restate the plan in chat first" in body
    assert "Never claim the installment was prepared or recorded unless" in body


def test_subscription_editor_skill_owns_editor_contract() -> None:
    from tests.test_tools_registry_golden import _build_registry

    skills = SkillRegistry.default()
    manifest = skills.get("subscription-editor")
    assert manifest is not None
    assert manifest.enabled_by_default is True
    assert manifest.priority >= 90

    tool_names = {tool.name for tool in _build_registry().tool_defs}
    assert set(manifest.allowed_tools) <= tool_names
    assert {
        "Skill",
        "ask_user_question",
        "subscription_search",
        "propose_subscription_change",
    } <= set(manifest.allowed_tools)

    body = skills.load_body("subscription-editor")
    assert body is not None
    assert "search existing subscriptions by name/source_url" in body
    assert "only a unique strong match" in body
    assert "Multiple or weak subscription matches require `ask_user_question`" in body
    assert (
        "Missing required subscription fields for create/update/pause/resume/delete"
        in body
    )
    assert "Prefer pause over delete" in body
    assert "delete only removes the subscription plan, not history" in body
    assert (
        "Create requires explicit `name`, `amount`, `currency`, `frequency`, "
        "`billing_anchor_date`, `account_id`, `category_id`, `tags`, `auto_post`, "
        "and `active`"
    ) in body
    assert "no agent-side defaulting" in body
    assert "Update uses `subscription_id` plus `patch`" in body
    assert "pause/resume/delete only target `subscription_id`" in body
    assert "no inline edits" in body
    assert "old single-create subscription proposal flow" in body


def test_goal_builder_skill_owns_archive_and_funded_contract() -> None:
    body = SkillRegistry.default().load_body("goal-builder")
    assert body is not None
    assert "never auto-completes the Goal" in body
    assert "never set `status=archived`" in body
    assert "dedicated archive workflow" in body
