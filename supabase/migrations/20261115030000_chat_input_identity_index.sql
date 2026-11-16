-- Non-unique: old duplicate identities remain visible to conflict validation.
-- RuntimeStore bootstrap creates the same index for local/desktop databases.
BEGIN;
SET LOCAL search_path = memory, public;
SET LOCAL lock_timeout = '10s';
SET LOCAL statement_timeout = '120s';
CREATE INDEX IF NOT EXISTS idx_chat_turn_inputs_client_identity
    ON chat_turn_inputs (user_id, session_id, client_user_message_id)
    WHERE client_user_message_id IS NOT NULL;
COMMIT;
