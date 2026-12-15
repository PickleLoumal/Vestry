"""Library failures must not turn mandatory protocols into unknown skills."""

import json
import re
from pathlib import Path

import pytest

from vestry.runtime.skills import loader
from vestry.runtime.skills import registry as registry_module
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.skill_tool import skill_tool_handler


def _write_skill(root: Path, skill_id: str, *, extra: str = "") -> Path:
    directory = root / skill_id
    directory.mkdir(exist_ok=True)
    path = directory / "SKILL.md"
    path.write_text(
        f"---\nname: {skill_id}\ndisplay_name: Test\nversion: '1'\n"
        f"priority: 50\ndescription: Test\nwhen_to_use: Test\n{extra}"
        "---\n\n# Protocol\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "extra", ["enabled_by_default: true\n", "paths: ['/overview']\n"]
)
def test_invalid_builtin_cannot_be_silently_omitted(tmp_path, monkeypatch, extra):
    _write_skill(tmp_path, "valid")
    invalid = _write_skill(tmp_path, "invalid", extra=extra)
    monkeypatch.setattr(loader, "_LIBRARY_ROOT", tmp_path)

    with pytest.raises(ValueError, match="Invalid runtime skill") as error:
        SkillRegistry.default()
    assert str(invalid) in str(error.value)
    assert extra.split(":", 1)[0] in str(error.value)


@pytest.mark.parametrize("failure", ["missing", "empty", "invalid_yaml"])
def test_unloadable_builtin_is_rejected_with_its_path(tmp_path, monkeypatch, failure):
    path = _write_skill(tmp_path, "broken")
    if failure == "missing":
        path.unlink()
    elif failure == "empty":
        path.write_text(path.read_text().replace("# Protocol", ""))
    else:
        path.write_text("---\nname: [\n---\n# Protocol\n")
    monkeypatch.setattr(loader, "_LIBRARY_ROOT", tmp_path)

    with pytest.raises(ValueError, match="Invalid runtime skill") as error:
        SkillRegistry.default()
    assert str(path) in str(error.value)


def test_registry_refresh_rejects_corruption_and_recovers(tmp_path, monkeypatch):
    path = _write_skill(tmp_path, "demo")
    monkeypatch.setattr(loader, "_LIBRARY_ROOT", tmp_path)
    registry_module.clear_skill_registry_cache()
    try:
        assert registry_module.get_skill_registry().get("demo") is not None
        _write_skill(tmp_path, "demo", extra="enabled_by_default: true\n")
        # Production lookups reuse a bounded-TTL snapshot. Explicit refresh
        # represents installation/development change notification.
        with pytest.raises(ValueError, match="enabled_by_default"):
            registry_module.get_skill_registry(refresh=True)
        # A known-broken refresh must not fall back to the previously valid
        # snapshot for the rest of the TTL.
        with pytest.raises(ValueError, match="enabled_by_default"):
            registry_module.get_skill_registry()
        _write_skill(tmp_path, "demo")
        assert registry_module.get_skill_registry().get("demo") is not None
        path.unlink()
        with pytest.raises(ValueError, match=r"SKILL\.md"):
            registry_module.get_skill_registry(refresh=True)
    finally:
        registry_module.clear_skill_registry_cache()


def test_registry_ttl_refresh_fails_closed_and_recovers(tmp_path, monkeypatch):
    _write_skill(tmp_path, "demo")
    monkeypatch.setattr(loader, "_LIBRARY_ROOT", tmp_path)
    clock = [100.0]
    monkeypatch.setattr(registry_module, "monotonic", lambda: clock[0])
    registry_module.clear_skill_registry_cache()
    try:
        registry = registry_module.get_skill_registry()
        _write_skill(tmp_path, "demo", extra="enabled_by_default: true\n")
        assert registry_module.get_skill_registry() is registry
        clock[0] += registry_module.SKILL_REGISTRY_RECHECK_SECONDS
        with pytest.raises(ValueError, match="enabled_by_default"):
            registry_module.get_skill_registry()
        with pytest.raises(ValueError, match="enabled_by_default"):
            registry_module.get_skill_registry()
        _write_skill(tmp_path, "demo")
        assert registry_module.get_skill_registry().get("demo") is not None
    finally:
        registry_module.clear_skill_registry_cache()


@pytest.mark.asyncio
async def test_every_builtin_is_loadable_and_shares_its_preview_body():
    registry = SkillRegistry.default()
    for manifest in registry.manifests_in_listing_order():
        result = await skill_tool_handler({"skill": manifest.id})
        assert not result.get("error"), (manifest.id, result)
        body = registry.load_body(manifest.id)
        assert body
        assert result["protocol_markdown"].endswith(body)
        assert registry.load_source_file_markdown(manifest.id, "SKILL.md") == body


def test_specialized_ledger_workflows_are_discoverable_from_their_manifests():
    from vestry.runtime.skills.catalog_formatter import format_skill_catalog_markdown

    registry = SkillRegistry.default()
    catalog = format_skill_catalog_markdown(registry)
    for skill_id in (
        "subscription-editor",
        "goal-builder",
        "installment-plans",
        "pf-intertemporal-planning",
    ):
        assert f"`{skill_id}`" in catalog
        assert registry.load_body(skill_id)


@pytest.mark.asyncio
async def test_catalog_api_and_source_api_share_the_loaded_protocol():
    from vestry.presentation.routers.agents import (
        get_skill_source_file,
        get_skills_catalog,
    )

    catalog = await get_skills_catalog(current_user=object())
    subscription = next(
        item for item in catalog.items if item.id == "subscription-editor"
    )
    source = await get_skill_source_file(
        skill_id=subscription.id, file_name="SKILL.md", current_user=object()
    )
    loaded = await skill_tool_handler({"skill": subscription.id})
    assert subscription.body_markdown == source.markdown
    assert subscription.domain == "personal_finance"
    # The API's shared schema trims surrounding string whitespace.
    assert loaded["protocol_markdown"].rstrip().endswith(source.markdown)


@pytest.mark.asyncio
async def test_bookkeeping_reads_compile_against_the_native_catalog():
    from vestry.application.services.vql import build_domain_engine
    from vestry.orchestrator.tool_invocation import validate_tool_arguments
    from vestry.orchestrator.tools.vql import make_vql_read_tools
    from vestry.orchestrator.vql_runtime import prepare_vql

    skill = await skill_tool_handler({"skill": "bookkeeping"})
    reads = [
        json.loads(example)
        for example in re.findall(r'`(\{"domain":.*?\})`', skill["protocol_markdown"])
    ]
    assert {q["domain"] for q in reads} >= {"account", "transaction"}
    service = build_domain_engine(None)
    query, _ = make_vql_read_tools(service, None)
    for read in reads:
        prepared = query.runtime.prepare_arguments(
            validate_tool_arguments(query, read), None
        )
        await prepare_vql(prepared.handler_arguments["program"], None, engine=service)


@pytest.mark.asyncio
async def test_bookkeeping_payment_example_uses_the_active_command_contract():
    from pydantic import ValidationError

    from vestry.application.services.ledger_commands.approval_catalog import (
        resolve_proposal_command,
    )
    from vestry.application.services.ledger_commands.catalog import resolve_command

    entry = await skill_tool_handler({"skill": "bookkeeping"})
    assert "payments.md" in entry["available_resources"]
    resource = SkillRegistry.default().load_source_file_markdown(
        "bookkeeping", "payments.md"
    )
    (example,) = re.findall(r"```json\n(.*?)\n```", resource, re.S)
    parameters = json.loads(example)
    direct = resolve_command("payment", "pay_statement").parameters
    approval = resolve_proposal_command("payment", "pay_statement").parameters
    assert direct.model_validate(parameters).funding_amount == 626
    bound = {**parameters, "source_result_id": "sample-payment-options"}
    assert approval.model_validate(bound).custom_amount == 80
    with pytest.raises(ValidationError):
        approval.model_validate(parameters)
    with pytest.raises(ValidationError):
        direct.model_validate(bound)
