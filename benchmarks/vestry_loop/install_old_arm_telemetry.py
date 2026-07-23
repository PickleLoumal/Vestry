#!/usr/bin/env python3
"""Install the append-only tool audit overlay into the frozen old runtime.

The installer accepts only the exact source bytes from Vestry revision
``2808954332c863f26e2659bf3dc83b1d4b0f29ce``.  It leaves the old durable
journal implementation byte-for-byte unchanged and instruments only the tool
handler boundary.  The overlay can therefore observe old dispatch/replay
behavior without importing any new Vestry Loop implementation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

BASE_REVISION = "2808954332c863f26e2659bf3dc83b1d4b0f29ce"
BASE_DURABLE_SHA256 = (
    "20a981efb5bd7aa8d4faf4e182d8d4a7f061b39533cf390325ed596f5b719010"
)
BASE_HANDLER_SHA256 = (
    "0861820b783777613d6ec2ecade0d88b93f60105b3cdf0a409c0eb6dd30e96d9"
)
AUDIT_MODULE_SHA256 = (
    "4fff9106fb4313f86afc7ab7cb3560c03b00ba35ef4d41ce3eb31963c0f7d4fe"
)
PATCHED_HANDLER_SHA256 = (
    "9d61b6f6db46a0f5db0ba3c1db81b44f9fa620dbe764b5bb9049836225196ca1"
)
OVERLAY_MARKER = "# VESTRY_OLD_ARM_TOOL_AUDIT_OVERLAY_V1"
AUDIT_MODULE_RELATIVE = Path("vestry/runtime/old_arm_tool_audit.py")
DURABLE_RELATIVE = Path("vestry/runtime/durable_intent.py")
HANDLER_RELATIVE = Path("vestry/orchestrator/tool_runtime_handlers.py")


class InstallError(RuntimeError):
    """The target is not the frozen old runtime or cannot be safely patched."""


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _replace_once(source: str, old: str, new: str, *, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise InstallError(f"expected one {label} anchor, found {count}")
    return source.replace(old, new, 1)


def _patch_handler(source: str) -> str:
    source = _replace_once(
        source,
        "from __future__ import annotations\n",
        "from __future__ import annotations\n\n"
        f"{OVERLAY_MARKER}\n",
        label="overlay marker",
    )
    source = _replace_once(
        source,
        "import json\n",
        "import asyncio\nimport json\n",
        label="asyncio import",
    )
    source = _replace_once(
        source,
        "from vestry.attribution.tool_evidence import MaterializedToolEvidence\n",
        "from vestry.attribution.tool_evidence import (\n"
        "    MaterializedToolEvidence,\n"
        "    source_revision_for_tool_result,\n"
        ")\n",
        label="source-revision import",
    )
    source = _replace_once(
        source,
        "from vestry.runtime.durable_intent import DurableIntentCheckpointStore\n",
        "from vestry.runtime.durable_intent import DurableIntentCheckpointStore\n"
        "from vestry.runtime.old_arm_tool_audit import (\n"
        "    OldArmToolExecutionAttempt,\n"
        "    OldArmToolExecutionAudit,\n"
        ")\n",
        label="audit import",
    )
    source = _replace_once(
        source,
        '''            decision = None
            if journal_enabled:
                assert intent_store is not None
                decision = await intent_store.begin_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    call_id=call_id,
                    provider_turn=get_active_tool_provider_turn(),
                    tool_name=_name,
                    arguments=arguments,
                    read_only=read_only,
                )
            if decision is not None and decision.action == "uncertain":
''',
        '''            provider_turn = get_active_tool_provider_turn()
            audit: OldArmToolExecutionAudit | None = None
            attempt: OldArmToolExecutionAttempt | None = None
            if journal_enabled:
                assert intent_store is not None
                audit = OldArmToolExecutionAudit(
                    intent_store=intent_store,
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                )
                attempt = OldArmToolExecutionAttempt.create(
                    provider_call_id=call_id,
                    provider_turn=provider_turn,
                    tool_name=_name,
                    arguments=arguments,
                    read_only=read_only,
                )
                await audit.record(attempt, "logical_admitted")
            decision = None
            if journal_enabled:
                assert intent_store is not None
                decision = await intent_store.begin_tool_execution(
                    user_id=intent_user_id or "",
                    session_id=intent_session_id or "",
                    run_id=intent_run_id or "",
                    lease_id=intent_lease_id or "",
                    call_id=call_id,
                    provider_turn=provider_turn,
                    tool_name=_name,
                    arguments=arguments,
                    read_only=read_only,
                )
            if audit is not None and attempt is not None and decision is not None:
                await audit.record(
                    attempt,
                    {
                        "execute": "journal_claimed",
                        "replay": "replay",
                        "uncertain": "uncertain",
                    }[decision.action],
                    journal_call_id=call_id,
                )
            if decision is not None and decision.action == "uncertain":
''',
        label="logical-decision audit",
    )
    source = _replace_once(
        source,
        '''            else:
                try:
                    handler_arguments = (
''',
        '''            else:
                if audit is not None and attempt is not None:
                    await audit.record(
                        attempt,
                        "physical_started",
                        journal_call_id=call_id,
                    )
                try:
                    handler_arguments = (
''',
        label="physical-start audit",
    )
    source = _replace_once(
        source,
        '''                    output = to_jsonable_python(
                        output,
                        temporal_mode="iso8601",
                        timedelta_mode="iso8601",
                    )
                except Exception as exc:
''',
        '''                    output = to_jsonable_python(
                        output,
                        temporal_mode="iso8601",
                        timedelta_mode="iso8601",
                    )
                except asyncio.CancelledError:
                    if audit is not None and attempt is not None:
                        await audit.record(
                            attempt,
                            "physical_cancelled",
                            journal_call_id=call_id,
                            outcome="cancelled",
                        )
                    raise
                except Exception as exc:
''',
        label="physical-cancel audit",
    )
    source = _replace_once(
        source,
        '''                            output["error_detail"] = thaw_json_value(
                                freeze_json_value(detail)
                            )
                if journal_enabled:
''',
        '''                            output["error_detail"] = thaw_json_value(
                                freeze_json_value(detail)
                            )
                except BaseException as exc:
                    if audit is not None and attempt is not None:
                        await audit.record(
                            attempt,
                            "physical_failed",
                            journal_call_id=call_id,
                            outcome=exc.__class__.__name__,
                        )
                    raise
                if journal_enabled:
''',
        label="physical-failure audit",
    )
    source = _replace_once(
        source,
        '''                        call_id=call_id,
                        output=output,
                    )

            if (
''',
        '''                        call_id=call_id,
                        output=output,
                    )
                if audit is not None and attempt is not None:
                    result_revision = None
                    if isinstance(output, dict) and output.get("error") is not True:
                        try:
                            result_revision = source_revision_for_tool_result(
                                tool_name=_name,
                                payload=output,
                            )
                        except Exception:
                            result_revision = None
                    await audit.record(
                        attempt,
                        "physical_completed",
                        journal_call_id=call_id,
                        result_source_revision=result_revision,
                        outcome=(
                            "error"
                            if isinstance(output, dict)
                            and output.get("error") is True
                            else "success"
                        ),
                    )

            if (
''',
        label="physical-completion audit",
    )
    return source


def _atomic_write(path: Path, payload: bytes, *, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.chmod(mode)
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _compile(path: Path, payload: bytes) -> None:
    try:
        compile(payload, str(path), "exec")
    except SyntaxError as exc:
        raise InstallError(f"patched source does not compile: {path}") from exc


def install(source_dir: Path, *, check_only: bool = False) -> dict[str, str]:
    source_dir = source_dir.expanduser().resolve()
    durable_path = source_dir / DURABLE_RELATIVE
    handler_path = source_dir / HANDLER_RELATIVE
    audit_path = source_dir / AUDIT_MODULE_RELATIVE
    template_path = Path(__file__).with_name("old_arm_tool_audit.py")

    for path in (durable_path, handler_path, template_path):
        if not path.is_file():
            raise InstallError(f"required source file is missing: {path}")

    durable_bytes = durable_path.read_bytes()
    if _sha256(durable_bytes) != BASE_DURABLE_SHA256:
        raise InstallError(
            "durable_intent.py is not the frozen old-arm source; refusing overlay"
        )

    handler_bytes = handler_path.read_bytes()
    handler_source = handler_bytes.decode("utf-8")
    template_bytes = template_path.read_bytes()
    if _sha256(template_bytes) != AUDIT_MODULE_SHA256:
        raise InstallError("old-arm audit template integrity check failed")
    installed = OVERLAY_MARKER in handler_source
    if installed:
        if not audit_path.is_file():
            raise InstallError("patched handler exists without its audit module")
        audit_bytes = audit_path.read_bytes()
        if audit_bytes != template_bytes:
            raise InstallError("installed old-arm audit module differs from template")
        patched_bytes = handler_bytes
        if _sha256(patched_bytes) != PATCHED_HANDLER_SHA256:
            raise InstallError("installed old-arm handler differs from overlay output")
        mode = "already_installed"
    else:
        if _sha256(handler_bytes) != BASE_HANDLER_SHA256:
            raise InstallError(
                "tool_runtime_handlers.py is not the frozen old-arm source; "
                "refusing a fuzzy or partial patch"
            )
        if audit_path.exists():
            raise InstallError("audit module already exists in an unpatched target")
        patched_bytes = _patch_handler(handler_source).encode("utf-8")
        if _sha256(patched_bytes) != PATCHED_HANDLER_SHA256:
            raise InstallError("generated old-arm handler integrity check failed")
        audit_bytes = template_bytes
        mode = "validated" if check_only else "installed"

    _compile(handler_path, patched_bytes)
    _compile(audit_path, audit_bytes)

    if not check_only and not installed:
        _atomic_write(audit_path, audit_bytes, mode=0o644)
        _atomic_write(
            handler_path,
            patched_bytes,
            mode=handler_path.stat().st_mode & 0o777,
        )

    # This invariant is the behavior boundary: the old journal and all of its
    # dedupe/replay/uncertainty SQL remain byte-for-byte the clean revision.
    if _sha256(durable_path.read_bytes()) != BASE_DURABLE_SHA256:
        raise InstallError("durable journal changed while installing telemetry")

    audit_sha = _sha256(audit_bytes)
    handler_sha = _sha256(patched_bytes)
    overlay_sha = _sha256(
        json.dumps(
            {
                "audit_module_sha256": audit_sha,
                "base_revision": BASE_REVISION,
                "handler_sha256": handler_sha,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    return {
        "audit_module_sha256": audit_sha,
        "base_revision": BASE_REVISION,
        "durable_intent_sha256": BASE_DURABLE_SHA256,
        "handler_sha256": handler_sha,
        "mode": mode,
        "overlay_sha256": overlay_sha,
        "source_dir": str(source_dir),
    }


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        type=Path,
        required=True,
        help="Root of a clean git archive of the frozen old Vestry revision.",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate and compile the exact prospective overlay without writing.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    try:
        result = install(args.source_dir, check_only=args.check_only)
    except (InstallError, OSError, UnicodeError) as exc:
        print(f"old-arm telemetry install failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
