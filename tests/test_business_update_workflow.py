from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name: str) -> dict:
    # BaseLoader preserves GitHub's `on` key instead of YAML 1.1 boolean coercion.
    return yaml.load(
        (ROOT / ".github/workflows" / name).read_text(), Loader=yaml.BaseLoader
    )


def test_refresh_skips_uv_and_its_post_job_but_runs_publisher_regressions():
    config = workflow("desktop-business-update.yml")
    job = config["jobs"]["publish"]
    steps = job["steps"]
    uv = next(
        step for step in steps if step.get("uses", "").startswith("astral-sh/setup-uv@")
    )
    behavior = next(
        step for step in steps if step.get("name") == "Verify business behavior"
    )
    contracts = next(
        step for step in steps if step.get("name") == "Verify publisher contracts"
    )

    assert (
        config["on"]["workflow_dispatch"]["inputs"]["refresh_only"]["type"] == "boolean"
    )
    assert config["on"]["schedule"]
    assert (
        job["env"]["REFRESH_ONLY"]
        == "${{ github.event_name == 'schedule' || inputs.refresh_only }}"
    )
    assert (
        uv["if"]
        == behavior["if"]
        == "steps.runtime.outputs.enabled == 'true' && env.REFRESH_ONLY != 'true'"
    )
    assert contracts["if"] == "steps.runtime.outputs.enabled == 'true'"
    assert "desktop/test/business-publisher.test.cjs" in contracts["run"]
    assert "tests/test_business_update_workflow.py" in behavior["run"]
    assert config["concurrency"]["cancel-in-progress"] == "false"


@pytest.mark.parametrize("refresh", ["true", "false"])
def test_runtime_resolution_skips_bootstrap_lookup_only_for_refresh(tmp_path, refresh):
    step = next(
        step
        for step in workflow("desktop-business-update.yml")["jobs"]["publish"]["steps"]
        if step.get("id") == "runtime"
    )
    # In an empty checkout, code publication must fail; freshness needs no tag.
    output = tmp_path / "output"
    result = subprocess.run(
        ["/bin/bash", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "REQUESTED_VERSION": "0.2.99",
            "REFRESH_ONLY": refresh,
            "GITHUB_OUTPUT": str(output),
        },
        capture_output=True,
        text=True,
    )
    if refresh == "true":
        assert result.returncode == 0, result.stderr
        assert output.read_text() == "enabled=true\n"
    else:
        assert result.returncode != 0
        assert not output.exists()


def test_bootstrap_inventory_error_stops_before_signing(tmp_path):
    config = workflow("desktop-beta.yml")
    step = next(
        step
        for job in config["jobs"].values()
        for step in job.get("steps", [])
        if step.get("name")
        == "Initialize signed business feed for the installed runtime"
    )
    contract = (
        tmp_path
        / "desktop/release/mac-arm64/Vestry.app/Contents/Resources/backend"
        / "business-update-contract.json"
    )
    contract.parent.mkdir(parents=True)
    contract.write_text("{}")
    binary = tmp_path / "bin"
    binary.mkdir()
    node = binary / "node"
    node.write_text('#!/bin/sh\necho "inventory unavailable" >&2\nexit 42\n')
    node.chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", "-c", step["run"]],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": str(binary),
            "RELEASE_CHANNEL": "beta",
            "RELEASE_VERSION": "0.2.99",
            "RELEASE_REPOSITORY": "example/releases",
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 42, result.stderr
    assert result.stderr.strip() == "inventory unavailable"
    assert "already exists" not in result.stdout


def test_publishing_step_propagates_publisher_failure(tmp_path):
    step = next(
        step
        for step in workflow("desktop-business-update.yml")["jobs"]["publish"]["steps"]
        if step.get("name") == "Publish immutable files, then timestamp"
    )
    (tmp_path / "desktop/business-update-output/business-beta-0.2.99").mkdir(
        parents=True
    )
    binary = tmp_path / "bin"
    binary.mkdir()
    node = binary / "node"
    node.write_text("#!/bin/sh\nexit 42\n")
    node.chmod(0o755)
    result = subprocess.run(
        ["/bin/bash", "-c", step["run"]],
        cwd=tmp_path,
        env={**os.environ, "PATH": f"{binary}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 42, result.stderr
