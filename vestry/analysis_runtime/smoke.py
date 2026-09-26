"""Packaged-runtime smoke for Vestry's unified command workspace."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import tempfile
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_BACKEND_ROOT))

from vestry.analysis_runtime import (  # noqa: E402
    AnalysisDataFile,
    AnalysisExecRequest,
    AnalysisExecutionPolicy,
    AnalysisWorkspaceScope,
    AnalysisWorkspaceService,
    AnalysisWriteRequest,
    resolve_native_analysis_sandbox,
)

_SMOKE_EXECUTION_POLICY = AnalysisExecutionPolicy(terminate_grace_seconds=0.5)


async def _terminal_result(service, result):
    while not result.terminal:
        result = await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id=result.workspace_scope.session_scope_id,
                session_id=result.session_id,
                yield_time_ms=10_000,
            )
        )
    return result


async def _run_smoke(workspace_root: Path) -> dict[str, object]:
    native_sandbox = resolve_native_analysis_sandbox()
    workspace_id = f"smoke-{uuid.uuid4().hex}"
    scope = AnalysisWorkspaceScope.create(
        workspace_id=workspace_id,
        session_scope_id=f"smoke-session-{uuid.uuid4().hex}",
        ledger_scope_id=f"smoke-ledger-{uuid.uuid4().hex}",
    )
    service = AnalysisWorkspaceService(
        workspace_root,
        execution_policy=_SMOKE_EXECUTION_POLICY,
    )
    await service.initialize(native_sandbox)
    try:
        command = r"""cd "$VESTRY_DATA_DIR" && python - <<'PY'
import io
import json
import os
from decimal import Decimal
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import numpy_financial as npf
import openpyxl
import pandas as pd
from scipy import stats
import seaborn as sns
import statsmodels.api as sm
import xlsxwriter
from sklearn.linear_model import LinearRegression

data_dir = Path(os.environ["VESTRY_DATA_DIR"])
frame = pd.read_csv(data_dir / "balances.csv")
values = frame["balance"].to_numpy(dtype=float)
assert np.isclose(stats.zscore(values).mean(), 0.0)
design = sm.add_constant(np.arange(len(values), dtype=float))
assert sm.OLS(values, design).fit().params.shape == (2,)
assert LinearRegression().fit(design[:, 1:], values).coef_.shape == (1,)
assert npf.npv(0.05, [-100.0, 60.0, 60.0]) > 0
workbook = openpyxl.Workbook()
workbook.active["A1"] = "analysis"
xlsx_buffer = io.BytesIO()
with xlsxwriter.Workbook(xlsx_buffer, {"in_memory": True}) as xlsx:
    xlsx.add_worksheet("analysis").write(0, 0, "ok")

outputs = Path(os.environ["VESTRY_OUTPUTS_DIR"])
(Path(os.environ["VESTRY_WORKSPACE_DIR"]) / "balance-note.txt").write_text("ready")
figure, axis = plt.subplots(figsize=(4, 2.5))
sns.lineplot(data=frame, x="month", y="balance", marker="o", ax=axis)
figure.tight_layout()
figure.savefig(outputs / "balance.png", format="png")
plt.close(figure)

result = {
    "values": [{
        "key": "ending_balance",
        "value": str(Decimal(str(frame["balance"].iloc[-1]))),
        "currency": "HKD",
        "measure": "ending_balance",
        "calculation_method": "last_observation",
    }],
    "artifacts": [{
        "artifact_id": "balance-chart",
        "relative_path": "balance.png",
        "mime_type": "image/png",
    }],
}
Path(os.environ["VESTRY_RESULTS_PATH"]).write_text(json.dumps(result))
print(frame.to_json(orient="records"))
PY"""
        chart = await _terminal_result(
            service,
            await service.analysis_exec(
                AnalysisExecRequest(
                    workspace_scope=scope,
                    command=command,
                    data_files=(
                        AnalysisDataFile.from_bytes(
                            source_id="balances-csv",
                            relative_path="balances.csv",
                            media_type="text/csv",
                            content=(
                                b"month,balance\n"
                                b"2026-01,1200\n"
                                b"2026-02,1350\n"
                                b"2026-03,1425\n"
                            ),
                            metadata={"smoke": True},
                        ),
                    ),
                    yield_time_ms=250,
                )
            ),
        )
        if chart.status != "succeeded" or chart.values[0].value != "1425":
            raise RuntimeError(
                f"scientific command failed: {chart.error_code} "
                f"{chart.error_message or chart.stderr.text[-500:]}"
            )
        if chart.receipt is None or not chart.receipt.data_files:
            raise RuntimeError("execution receipt omitted the projected data lineage")
        _, artifact = service.resolve_artifact(
            workspace_id,
            chart.execution_id,
            "balance-chart",
            expected_session_scope_id=scope.session_scope_id,
        )
        with artifact:
            payload = artifact.read()
        if not payload.startswith(b"\x89PNG\r\n\x1a\n"):
            raise RuntimeError("analysis artifact is not a PNG")

        persistent = await _terminal_result(
            service,
            await service.analysis_exec(
                AnalysisExecRequest(
                    workspace_scope=scope,
                    command=(
                        'python -c "from pathlib import Path; '
                        "print(Path('balance-note.txt').read_text())\""
                    ),
                )
            ),
        )
        if (
            persistent.status != "succeeded"
            or persistent.stdout.text.strip() != "ready"
        ):
            raise RuntimeError("workspace persistence probe failed")
        if persistent.data_files != chart.data_files:
            raise RuntimeError("later command lost inherited data lineage")
        if persistent.receipt is None or "balance-note.txt" not in {
            item.relative_path for item in persistent.receipt.workspace_input_files
        }:
            raise RuntimeError("later command lost persistent workspace lineage")

        running = await service.analysis_exec(
            AnalysisExecRequest(
                workspace_scope=scope,
                command="while :; do sleep 1; done",
                yield_time_ms=250,
            )
        )
        if running.status != "running":
            raise RuntimeError("long-running command did not yield a process handle")
        cancelled = await service.analysis_write(
            AnalysisWriteRequest(
                session_scope_id=scope.session_scope_id,
                session_id=running.session_id,
                terminate=True,
                yield_time_ms=250,
            )
        )
        if cancelled.status != "cancelled":
            raise RuntimeError("analysis termination probe failed")

        node_status = "unavailable"
        if shutil.which("node") is not None:
            node = await _terminal_result(
                service,
                await service.analysis_exec(
                    AnalysisExecRequest(
                        workspace_scope=scope,
                        command="node -e 'console.log(6 * 7)'",
                    )
                ),
            )
            node_status = node.status
            if node.status != "succeeded" or node.stdout.text.strip() != "42":
                raise RuntimeError("installed JavaScript runtime probe failed")

        return {
            "artifact_bytes": len(payload),
            "artifact_sha256": chart.artifacts[0].sha256,
            "data_manifest_sha256": chart.data_manifest_sha256,
            "receipt_sha256": chart.receipt.receipt_sha256,
            "workspace_input_manifest_sha256": (
                persistent.receipt.workspace_input_manifest_sha256
            ),
            "terminate_status": cancelled.status,
            "chart_status": chart.status,
            "javascript_status": node_status,
            "ok": True,
            "shell_status": persistent.status,
        }
    finally:
        await service.aclose()


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--workspace-root",
        type=Path,
        help="Private analysis-workspace root; a temporary root is used by default.",
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    try:
        if args.workspace_root is not None:
            result = asyncio.run(_run_smoke(args.workspace_root.resolve()))
        else:
            with tempfile.TemporaryDirectory(prefix="vestry-analysis-smoke-") as root:
                result = asyncio.run(_run_smoke(Path(root)))
    except BaseException as exc:
        print(
            json.dumps(
                {"error": type(exc).__name__, "message": str(exc)[:500], "ok": False},
                sort_keys=True,
                separators=(",", ":"),
            ),
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
