"""Replay stop ablations in process without editing runtime files.

Usage: source venv/bin/activate && python scripts/experiments/chat_stop_ablation.py full
Variants: baseline, release_only, priority, full, no_lease_guard.
Set VESTRY_TEST_RAG_POSTGRES_DSN to enable connection-local PostgreSQL tests.
"""

import importlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
variant = sys.argv[1]

BASELINE = "d971497d2"
actor = subprocess.check_output(
    ["git", "show", f"{BASELINE}:vestry/runtime/session_actor.py"], cwd=ROOT, text=True
)
intent = subprocess.check_output(
    ["git", "show", f"{BASELINE}:vestry/runtime/durable_intent.py"], cwd=ROOT, text=True
)


def replace(source, old, new):
    assert source.count(old) == 1, (source.count(old), old[:80])
    return source.replace(old, new)


if variant in {"release_only", "priority", "full", "no_lease_guard"}:
    start = actor.index(
        "                if self._closed:\n",
        actor.index(
            "        except asyncio.CancelledError:",
            actor.index("    async def _run_turn"),
        ),
    )
    end = actor.index("                if cancel_requested:\n", start)
    actor = (
        actor[:start]
        + """                if self._closed:
                    try:
                        # The intent owns resumability. A public Questions row
                        # does not keep the stopped executor's lease alive.
                        preserve_pending = await self._intent_store.exists_active(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=run_id,
                        )
                        if preserve_pending and intent_lease_id is not None:
                            await self._release_intent_checkpoint(
                                run_id=run_id,
                                lease_id=intent_lease_id,
                            )
                    except Exception as exc:
                        logger.warning(
                            "session_actor_shutdown_intent_check_failed",
                            session_id=self.session_id,
                            run_id=run_id,
                            error=str(exc),
                        )
"""
        + actor[end:]
    )


if variant in {"priority", "full", "no_lease_guard"}:
    actor = replace(
        actor,
        """            elif (
                status == "active"
                and await self._intent_store.abandon_unclaimed_cancellation(""",
        """            elif await self._intent_store.abandon_unclaimed_cancellation(""",
    )
    actor = replace(
        actor,
        """                    run_id=run_id,
                )
            ):
                self._next_abort_seq = await self._next_seq_for_run(run_id)
                await self._emit_aborted(run_id, reason="interrupted")

    def _resolve_interrupt_responses""",
        """                run_id=run_id,
            ):
                self._next_abort_seq = await self._next_seq_for_run(run_id)
                await self._emit_aborted(run_id, reason="interrupted")
            else:
                # A remote/crashed owner may still hold a valid lease. Stop
                # fences new work now; reconcile once that lease expires.
                states = await self._intent_store.list_states(
                    user_id=self.owner_user_id,
                    session_id=self.session_id,
                )
                for state in states:
                    if state.run_id == run_id:
                        self._schedule_continuation_recovery(
                            state.retry_after_seconds or 0.05
                        )
                        break

    def _resolve_interrupt_responses""",
    )
    actor = replace(
        actor,
        """        with ledger_owner_scope(self.owner_user_id):
            live_intent_states = []""",
        """        with ledger_owner_scope(self.owner_user_id):
            # The turn already owns the durable Stop decision. Honor it before
            # any permission/intent recovery, including a crash before its
            # execution fence was written. No second recovery state is needed.
            if active_turn is not None and active_turn.interrupt_requested:
                await self._request_interrupt(active_turn.id)
                return
            live_intent_states = []""",
    )
    actor = replace(
        actor,
        """            if intent_claim is None:
                active_intent = await self._intent_store.exists_active(""",
        """            if intent_claim is None:
                active = await self._turn_control.active_turn(
                    user_id=owner_id,
                    thread_id=self.session_id,
                )
                if (active is not None and active.id == run_id
                        and active.interrupt_requested):
                    # Stop won between the permission claim and intent takeover.
                    # Release the claim and use the same interrupt path; this
                    # is not a retryable continuation failure.
                    await self._release_tool_permission_continuation_claim(
                        op, user_id=owner_id
                    )
                    await self._request_interrupt(run_id)
                    return
                active_intent = await self._intent_store.exists_active(""",
    )

if variant in {"full", "no_lease_guard"}:
    intent = replace(
        intent,
        """                  AND status = 'active' AND lease_id IS NULL
                  AND cancel_requested_at IS NOT NULL""",
        """                  AND cancel_requested_at IS NOT NULL
                  AND (
                      (status = 'active' AND lease_id IS NULL)
                      OR (status = 'claimed' AND (
                          lease_expires_at IS NULL OR lease_expires_at <= NOW()
                      ))
                  )""",
    )
    intent = replace(
        intent,
        '        """Terminalize an ownerless permission frontier '
        'after an exact Stop."""',
        '''        """Retire a cancelled frontier when no executor owns a valid lease.

        Expiry fences a crashed worker just as an explicit release does. Keep
        tool execution journals intact: an interrupted run does not imply its
        already-started side effects were rolled back.
        """''',
    )
if variant == "no_lease_guard":
    intent = replace(
        intent,
        """                      OR (status = 'claimed' AND (
                          lease_expires_at IS NULL OR lease_expires_at <= NOW()
                      ))""",
        """                      OR status = 'claimed' """,
    )

for name, source in [
    ("vestry.runtime.durable_intent", intent),
    ("vestry.runtime.session_actor", actor),
]:
    module = importlib.import_module(name)
    exec(compile(source, module.__file__, "exec"), module.__dict__)


raise SystemExit(
    pytest.main(["-q", "tests/test_chat_interrupt_recovery.py", "--tb=short"])
)
