"""The lookup index accelerates receipts without changing legacy identities."""

import json
import os
from pathlib import Path

import pytest

from tests.test_chat_history_projection_postgres import case as case
from vestry.runtime.chat_turn_control import ChatTurnControlError

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_HISTORY_TEST_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_forward_index_keeps_duplicates_nulls_and_owned_lookup(case):
    control, memory = case
    async with memory._connection() as conn:
        await conn.execute("DROP INDEX idx_chat_turn_inputs_client_identity")
        await conn.execute("""INSERT INTO chat_turn_inputs
            (user_id,session_id,turn_id,ordinal,client_user_message_id,input,state,committed_at)
            SELECT 'owner','thread','turn',n,'client-'||n,
                '[{"type":"text","text":"original"}]'::jsonb,'committed',now()
            FROM generate_series(0,9999) n""")
        await conn.execute("""INSERT INTO chat_turn_inputs
            (user_id,session_id,turn_id,ordinal,client_user_message_id,input,state,committed_at)
            VALUES ('owner','thread','turn',10000,'client-0',
              '[{"type":"text","text":"conflict"}]','committed',now()),
              ('owner','thread','turn',10001,NULL,'[]','committed',now()),
              ('other','thread','turn',0,'client-0','[]','committed',now())""")
        before = await conn.fetch(
            "SELECT * FROM chat_turn_inputs ORDER BY user_id,ordinal"
        )
        schema = await conn.fetchval("SELECT current_schema()")
        migration = (
            Path(__file__).parents[1]
            / "supabase/migrations/20261115030000_chat_input_identity_index.sql"
        ).read_text()
        migration = migration.replace(
            "SET LOCAL search_path = memory, public;",
            f'SET LOCAL search_path = "{schema}", public;',
        )
        await conn.execute(migration)
        await conn.execute(migration)
        assert (
            await conn.fetch("SELECT * FROM chat_turn_inputs ORDER BY user_id,ordinal")
            == before
        )
        await conn.execute("ANALYZE chat_turn_inputs")
        for mode in ("force_custom_plan", "force_generic_plan"):
            await conn.execute("SELECT set_config('plan_cache_mode',$1,false)", mode)
            plan = json.loads(
                await conn.fetchval(
                    """EXPLAIN (ANALYZE, FORMAT JSON)
                SELECT input FROM chat_turn_inputs
                WHERE user_id=$1 AND session_id=$2 AND client_user_message_id=$3""",
                    "owner",
                    "thread",
                    "new-client",
                )
            )[0]["Plan"]
            assert plan["Index Name"] == "idx_chat_turn_inputs_client_identity"
            assert plan.get("Rows Removed by Filter", 0) == 0
            assert plan["Actual Rows"] == 0
    with pytest.raises(ChatTurnControlError, match="different accepted input"):
        await control.input_admission(
            user_id="owner",
            thread_id="thread",
            client_user_message_id="client-0",
            input_items=({"type": "text", "text": "original"},),
        )
    receipt = await control.input_admission(
        user_id="other",
        thread_id="thread",
        client_user_message_id="client-0",
        input_items=(),
    )
    assert receipt.replayed
    assert (
        await control.input_admission(
            user_id="owner",
            thread_id="another",
            client_user_message_id="client-0",
            input_items=(),
        )
        is None
    )
