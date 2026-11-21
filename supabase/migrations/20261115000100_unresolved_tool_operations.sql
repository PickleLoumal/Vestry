set search_path = memory, public;

create index if not exists idx_intent_tool_execution_unresolved_operation
    on rag_intent_tool_executions (
        user_id, session_id, run_id, tool_name, arguments_hash
    )
    where execution_mode <> 'read'
      and (
          status in ('executing', 'uncertain')
          or output->>'side_effect_state' = 'uncertain'
      );
