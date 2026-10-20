"""Read composition must not pull the execution engine through package exports."""

import os
import subprocess
import sys

import pytest

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    response_terminal_disposition,
)


@pytest.mark.parametrize(
    "target",
    [
        "import vestry.presentation.app",
        "from vestry.presentation.dependencies.providers import get_session_manager; get_session_manager()",
        "from vestry.runtime.loop import RunEventEmitter",
    ],
)
def test_read_import_does_not_load_execution_modules(tmp_path, target):
    script = """
import sys
from pathlib import Path
from vestry.desktop.serve import _export_environment
_export_environment(Path(sys.argv[1]), 'postgresql://vestry@127.0.0.1:1/ledger', 'postgresql://vestry@127.0.0.1:1/runtime')
exec(sys.argv[2])
for module in ['vestry.runtime.loop.engine', 'vestry.runtime.loop.execution', 'vestry.runtime.loop.model_loop', 'vestry.memories.worker']:
    assert module not in sys.modules, module
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), target],
        capture_output=True,
        text=True,
        timeout=15,
        env={**os.environ, "OTEL_EXPORTER_OTLP_ENDPOINT": ""},
    )
    assert result.returncode == 0, result.stderr


def test_public_exports_keep_their_original_implementations_and_discovery():
    import importlib

    import vestry.runtime.loop as loop

    assert set(loop.__all__).issubset(dir(loop))
    for name in loop.__all__:
        module, attribute = loop._EXPORTS[name]
        assert getattr(loop, name) is getattr(
            importlib.import_module(module, loop.__name__), attribute
        )
    assert not hasattr(loop, "unknown_public_export")


@pytest.mark.parametrize(
    "finish_reason,terminal_status,expected",
    [
        (None, "completed", "completed"),
        ("stop", "incomplete", "incomplete"),
        ("length", "completed", "incomplete"),
        ("content_filter", "completed", "error"),
        ("network_error", "incomplete", "error"),
        ("sensitive", "completed", "error"),
        ("model_context_window_exceeded", "completed", "error"),
        ("insufficient_system_resource", "completed", "error"),
    ],
)
def test_response_commit_authority_still_requires_a_complete_successful_receipt(
    finish_reason, terminal_status, expected
):
    completion = ResponseCompleted(
        response_id="response",
        usage={"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
        finish_reason=finish_reason,
        terminal_status=terminal_status,
    )
    assert response_terminal_disposition(completion) == expected
