-- Allow comma-joined multi-select AI feedback reasons (e.g. incorrect,unclear).
alter table public.beta_feedback drop constraint if exists beta_feedback_reason_check;

alter table public.beta_feedback
  add constraint beta_feedback_reason_check check (
    reason is null
    or reason ~
      '^(incorrect|unclear|missing_context|tool_data_problem|other)(,(incorrect|unclear|missing_context|tool_data_problem|other))*$'
  );
