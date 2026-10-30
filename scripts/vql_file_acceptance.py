"""Isolated real-model API/WS benchmark. No CSV preparation or model mocks."""

import argparse
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from uuid import uuid4

import asyncpg
import httpx
import websockets
from vql_acceptance_storage import (
    DATABASE_PORT,
    STORE,
    database_dsn,
    database_options,
    record_experiment,
)

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/vql-implementation" / ("file-import-" + uuid4().hex[:10])
OUT.mkdir(parents=True)
HOME = STORE / "homes" / ("file-" + uuid4().hex[:10])
HOME.mkdir(mode=0o700)
DEV = Path.home() / "Library/Application Support/Vestry-Dev"
ACTOR = "d3f2cf12-6237-45d7-8224-03781e59cb80"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("file", type=Path)
parser.add_argument("--effort", choices=("none", "low", "high", "max"), default="high")
parser.add_argument("--context", type=Path, help="User-provided business context")
args = parser.parse_args()
SOURCE = args.file.resolve(strict=True)
PG = ROOT / "venv/lib/python3.13/site-packages/pgembed/pginstall/bin"
QUERY = (
    "请把这份账单的全部流水导入新账本，创建所需账户和分类，"  # noqa: RUF001
    "保留原有分类层级、账户、币种、标签和来源信息，并说明导入结果。"  # noqa: RUF001
)
if args.context:
    QUERY += "\n\n" + args.context.read_text().strip()
REPORT = {
    "isolated": True,
    "model": "deepseek-flash",
    "effort": args.effort,
    "query": QUERY,
    "home": str(HOME),
    "events": [],
    "experiment": record_experiment(
        OUT / "experiment",
        model="deepseek-flash",
        effort=args.effort,
        prompt=QUERY,
        input_file=str(SOURCE),
    ),
}


def save():
    p = OUT / "result.json"
    p.write_text(json.dumps(REPORT, ensure_ascii=False, indent=2, default=str))
    p.chmod(0o600)


async def main():
    options = database_options()
    setup = json.loads((OUT.parent / "setup.json").read_text())
    admin = await asyncpg.connect(database="postgres", **options)
    names = [
        "vestry_vql_file_" + uuid4().hex[:10] + suffix
        for suffix in ("_ledger", "_runtime")
    ]
    REPORT["databases"] = names
    save()
    env = os.environ.copy()
    pg_env = env | {"PGPASSWORD": options["password"]}
    for name, source in zip(names, (setup["ledger"], setup["runtime"]), strict=True):
        await admin.execute(f'CREATE DATABASE "{name}"')
        schema = HOME / (name + ".sql")
        subprocess.run(
            [
                str(PG / "pg_dump"),
                "-h",
                "127.0.0.1",
                "-p",
                str(DATABASE_PORT),
                "-U",
                "postgres",
                "--schema-only",
                "--no-owner",
                "--no-privileges",
                "-f",
                str(schema),
                source,
            ],
            env=pg_env,
            check=True,
        )
        with (HOME / (name + "-restore.log")).open("w") as log:
            subprocess.run(
                [
                    str(PG / "psql"),
                    "-h",
                    "127.0.0.1",
                    "-p",
                    str(DATABASE_PORT),
                    "-U",
                    "postgres",
                    "-d",
                    name,
                    "-v",
                    "ON_ERROR_STOP=1",
                    "-f",
                    str(schema),
                ],
                env=pg_env,
                stdout=log,
                stderr=log,
                check=True,
            )

    def dsn(name):
        return database_dsn(name)

    env.update(
        {
            "VESTRY_RUNTIME_MODE": "local_app",
            "VESTRY_DATA_HOME": str(HOME),
            "LEDGER_DB_MODE": "local",
            "LEDGER_DB_LOCAL_DSN": dsn(names[0]),
            "RUNTIME_DB_MODE": "local",
            "RUNTIME_DB_LOCAL_DSN": dsn(names[1]),
            "VESTRY_SESSION_SECRET": secrets.token_urlsafe(48),
            "VESTRY_DESKTOP_STARTUP_TOKEN": secrets.token_urlsafe(32),
            "VESTRY_PROVIDER_CREDENTIAL_KEY": (DEV / "provider_credential_key")
            .read_text()
            .strip(),
            "VESTRY_DESKTOP_NO_SPA": "1",
            "OTEL_SDK_DISABLED": "true",
            "SENTRY_DSN": "",
            "RECURRING_AUTO_POST_ENABLED": "false",
            "VESTRY_PROPOSAL_STORE_BACKEND": "postgres",
        }
    )
    for key, folder in [
        ("VESTRY_USER_UPLOAD_ROOT", "uploads"),
        ("VESTRY_ANALYSIS_WORKSPACE_ROOT", "analysis"),
        ("VESTRY_AUTOMATION_ROOT", "automations"),
        ("VESTRY_MEMORY_ROOT", "memory"),
        ("XDG_CACHE_HOME", "cache"),
        ("MPLCONFIGDIR", "mpl"),
    ]:
        env[key] = str(HOME / folder)
        (HOME / folder).mkdir()
    # Import application modules only after all database and filesystem owners are isolated.
    os.environ.update(env)
    from vestry.config import settings

    assert settings.ledger_db_dsn == dsn(names[0]) and settings.runtime_dsn == dsn(
        names[1]
    )
    live = await asyncpg.connect(
        database=setup["ledger"],
        server_settings={"default_transaction_read_only": "on"},
        **options,
    )
    head = await live.fetchval("select version_num from alembic_version")
    credential = await live.fetchrow(
        "select * from provider_credentials where owner_user_id=$1 and provider='deepseek'",
        ACTOR,
    )
    assert credential
    ledger = await asyncpg.connect(database=names[0], **options)
    await ledger.execute("insert into alembic_version(version_num) values($1)", head)
    await live.close()
    with (HOME / "migration.log").open("w") as log:
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            env=env,
            stdout=log,
            stderr=log,
            check=True,
        )
    await ledger.execute(
        "GRANT USAGE ON SCHEMA public TO vestry_credit_runtime; GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO vestry_credit_runtime; GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO vestry_credit_runtime"
    )
    await ledger.execute(
        "INSERT INTO provider_credentials(id,owner_user_id,provider,encrypted_secret,key_version) VALUES($1,$2,$3,$4,$5)",
        credential["id"],
        ACTOR,
        "deepseek",
        credential["encrypted_secret"],
        credential["key_version"],
    )
    del credential
    from vestry.application.services.profiles import ProfileService
    from vestry.ledger.db import close_ledger_engine
    from vestry.presentation.dependencies.auth import issue_user_session_cookie

    await ProfileService().get_or_create_from_supabase_claims(
        auth_user_id=ACTOR, email="file-acceptance@example.test"
    )
    cookie = (
        "vestry_session="
        + issue_user_session_cookie(user_id=ACTOR)
        + "; vestry_desktop_startup="
        + env["VESTRY_DESKTOP_STARTUP_TOKEN"]
    )
    await close_ledger_engine()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    base = f"http://127.0.0.1:{port}"
    REPORT["port"] = port
    log = (HOME / "server.log").open("w")
    bootstrap = HOME / "backend.py"
    bootstrap.write_text(
        "import sys\nsys.path.insert(0, "
        + repr(str(ROOT / "scripts"))
        + ")\nfrom vql_acceptance import capture_answer_drafts, capture_provider_turns\ncapture_answer_drafts()\ncapture_provider_turns()\nimport uvicorn\nuvicorn.run('vestry.presentation.app:app', host='127.0.0.1', port="
        + str(port)
        + ")\n"
    )
    env["PYTHONPATH"] = (
        str(STORE / "dependencies/vestry-vql-framework-20261015") + ":" + str(ROOT)
    )
    server = subprocess.Popen(
        [sys.executable, str(bootstrap)], cwd=ROOT, env=env, stdout=log, stderr=log
    )
    REPORT["server_pid"] = server.pid
    save()
    start = None
    ws = None
    try:
        async with httpx.AsyncClient(
            base_url=base, headers={"Cookie": cookie, "X-Vestry-User": "1"}, timeout=60
        ) as client:
            for _ in range(90):
                if server.poll() is not None:
                    raise RuntimeError("Isolated server failed; inspect server.log")
                try:
                    response = await client.get("/ready")
                    if response.status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            else:
                raise RuntimeError("Isolated server readiness timeout")
            me = await client.get("/auth/me")
            me.raise_for_status()
            assert me.json()["id"] == ACTOR
            preference = await client.put(
                "/agents/proposal-approval-preferences", json={"mode": "unlimited"}
            )
            preference.raise_for_status()
            assert preference.json()["mode"] == "unlimited"
            REPORT["baseline"] = dict(
                await ledger.fetchrow(
                    "select (select count(*) from accounts) accounts, (select count(*) from categories) categories, (select count(*) from transactions) transactions"
                )
            )
            assert all(v == 0 for v in REPORT["baseline"].values())
            thread = str(uuid4())
            REPORT["thread"] = thread
            upload_start = time.monotonic()
            with SOURCE.open("rb") as handle:
                uploaded = await client.post(
                    f"/agents/sessions/{thread}/attachments",
                    files={"file": (SOURCE.name, handle, "text/csv")},
                )
            uploaded.raise_for_status()
            REPORT["upload_seconds"] = time.monotonic() - upload_start
            attachment = {"type": "file", **uploaded.json()}
            save()
            print(
                "ISOLATED_READY",
                json.dumps(
                    {
                        "databases": names,
                        "model": REPORT["model"],
                        "baseline": REPORT["baseline"],
                        "artifact": str(OUT),
                    }
                ),
                flush=True,
            )
            ws = await websockets.connect(
                f"ws://127.0.0.1:{port}/agents/ws",
                origin="http://localhost:5173",
                additional_headers={"Cookie": cookie},
                subprotocols=["vestry.v2"],
                max_size=64 * 1024 * 1024,
                ping_timeout=120,
            )
            await ws.send(
                json.dumps(
                    {
                        "id": "subscribe",
                        "method": "vestry/subscribe",
                        "params": {"sessionId": thread, "afterSeq": 0},
                    }
                )
            )
            while True:
                f = json.loads(await ws.recv())
                if f.get("id") == "subscribe":
                    assert "error" not in f, f
                    break
            start = time.monotonic()
            await ws.send(
                json.dumps(
                    {
                        "id": "start",
                        "method": "turn/start",
                        "params": {
                            "threadId": thread,
                            "clientUserMessageId": str(uuid4()),
                            "input": [{"type": "text", "text": QUERY}, attachment],
                            "model": REPORT["model"],
                            "effort": REPORT["effort"],
                        },
                    }
                )
            )

            async def monitor():
                last = None
                while True:
                    counts = dict(
                        await ledger.fetchrow(
                            "select (select count(*) from accounts) accounts, (select count(*) from categories) categories, (select count(*) from transactions) transactions, (select count(*) from account_reconciliations) reconciliations"
                        )
                    )
                    if counts != last:
                        entry = {
                            "elapsed": round(time.monotonic() - start, 3),
                            "counts": counts,
                        }
                        REPORT.setdefault("database_timeline", []).append(entry)
                        save()
                        print("DB", json.dumps(entry), flush=True)
                        last = counts
                    await asyncio.sleep(0.5)

            monitor_task = asyncio.create_task(monitor())
            raw = HOME / "frames.jsonl"
            try:
                async with asyncio.timeout(180):
                    while True:
                        f = json.loads(await ws.recv())
                        elapsed = round(time.monotonic() - start, 3)
                        with raw.open("a") as h:
                            h.write(
                                json.dumps(
                                    {"elapsed": elapsed, "frame": f}, ensure_ascii=False
                                )
                                + "\n"
                            )
                        method = f.get("method")
                        p = f.get("params", {})
                        if f.get("id") == "start":
                            assert "error" not in f, f
                            REPORT["run_id"] = f["result"]["turn"]["id"]
                            save()
                        if method in (
                            "item/started",
                            "item/completed",
                            "vestry/toolPermission/requested",
                            "turn/completed",
                            "vestry/work/activity",
                            "vestry/tool/result",
                            "vestry/answer/document",
                        ):
                            entry = {"elapsed": elapsed, "method": method, "params": p}
                            REPORT["events"].append(entry)
                            save()
                            item = p.get("item", {})
                            print(
                                "EVENT",
                                elapsed,
                                method,
                                item.get("type"),
                                item.get("tool"),
                                p.get("activity_key"),
                                flush=True,
                            )
                            if (
                                method == "item/completed"
                                and item.get("type") == "agentMessage"
                            ):
                                print(
                                    "ASSISTANT_CHARS",
                                    len(item.get("text", "")),
                                    flush=True,
                                )
                        if method == "vestry/toolPermission/requested":
                            REPORT["unexpected_permission"] = p
                            REPORT["interaction_seconds"] = elapsed
                            save()
                            raise RuntimeError(
                                "Real-model import requested user interaction: "
                                + p["tool_name"]
                            )
                        if method == "turn/completed":
                            REPORT["turn_seconds"] = elapsed
                            REPORT["terminal"] = p
                            save()
                            break
            finally:
                monitor_task.cancel()
                await asyncio.gather(monitor_task, return_exceptions=True)
            await ws.close()
            ws = None
            REPORT["completed_at"] = time.time()
            REPORT["final_counts"] = dict(
                await ledger.fetchrow(
                    "select (select count(*) from accounts) accounts, (select count(*) from categories) categories, (select count(*) from transactions) transactions, (select count(*) from account_reconciliations) reconciliations, (select count(*) from proposal_groups) proposal_groups"
                )
            )
            REPORT["accounts"] = [
                dict(r)
                for r in await ledger.fetch("select * from accounts order by name")
            ]
            REPORT["reconciliations"] = [
                dict(r)
                for r in await ledger.fetch("select * from account_reconciliations")
            ]
            REPORT["journal_summary"] = [
                dict(r)
                for r in await ledger.fetch(
                    "select entry_kind,count(*) count from journal_entries group by entry_kind"
                )
            ]
            REPORT["final_categories"] = [
                dict(r) for r in await ledger.fetch("select * from categories")
            ]
            REPORT["transaction_totals"] = [
                dict(r)
                for r in await ledger.fetch(
                    "select currency,type,count(*) count,sum(amount) amount from current_transactions group by currency,type"
                )
            ]
            history = await client.get(f"/agents/sessions/{thread}/history")
            REPORT["history_status"] = history.status_code
            (OUT / "history.json").write_text(history.text)
            REPORT["transport_passed"] = (
                REPORT["terminal"]["turn"]["status"] == "completed"
                and not REPORT.get("unexpected_permission")
                and REPORT["final_counts"]["proposal_groups"] == 0
            )
            REPORT["quality_review"] = "pending"
            save()
            print(
                "FINISHED",
                json.dumps(
                    {
                        k: REPORT.get(k)
                        for k in (
                            "turn_seconds",
                            "final_counts",
                            "journal_summary",
                            "transport_passed",
                        )
                    },
                    default=str,
                ),
                flush=True,
            )
            assert REPORT["transport_passed"], (
                "Real-model turn did not complete without approval"
            )
    except BaseException as exc:
        REPORT["error"] = {"type": type(exc).__name__, "message": str(exc)[:600]}
        save()
        raise
    finally:
        if ws:
            if REPORT.get("run_id"):
                with suppress(Exception):
                    await ws.send(
                        json.dumps(
                            {
                                "id": "stop",
                                "method": "turn/interrupt",
                                "params": {
                                    "threadId": REPORT["thread"],
                                    "turnId": REPORT["run_id"],
                                },
                            }
                        )
                    )
            await ws.close()
        server.terminate()
        try:
            await asyncio.to_thread(server.wait, 30)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        log.close()
        await ledger.execute("delete from provider_credentials")
        await ledger.close()
        await admin.close()
        REPORT["credential_removed"] = True
        REPORT["server_stopped"] = True
        save()


if __name__ == "__main__":
    asyncio.run(main())
