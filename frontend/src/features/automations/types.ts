export type AutomationStatus = 'active' | 'paused' | 'completed'

export type AutomationRunStatus =
  | 'queued'
  | 'running'
  | 'needs_approval'
  | 'succeeded'
  | 'failed'
  | 'cancelled'

export type OnceAutomationSchedule = {
  kind: 'once'
  run_at: string
  timezone: string
}

export type CronAutomationSchedule = {
  kind: 'cron'
  expression: string
  timezone: string
}

export type AutomationSchedule = OnceAutomationSchedule | CronAutomationSchedule

export type AutomationExecutionConfig = {
  provider: string | null
  model: string | null
  template_id?: string | null
  options: Record<string, unknown>
  web_search: boolean
  skill_ids: string[]
  enabled_tool_names: string[]
}

export type AutomationGrant = {
  tool_name: string
  actions: ['invoke']
  scope: Record<string, unknown>
}

export type Automation = {
  id: string
  user_id: string
  name: string
  instruction: string
  status: AutomationStatus
  schedule: AutomationSchedule
  execution_config: AutomationExecutionConfig
  grants: AutomationGrant[]
  version: number
  next_run_at: string | null
  consecutive_failures: number
  pause_reason: string | null
  created_at: string
  updated_at: string
}

export type AutomationAttempt = {
  id: string
  run_id: string
  attempt_no: number
  chat_run_id: string
  session_id: string
  status: 'running' | 'needs_approval' | 'succeeded' | 'failed' | 'cancelled'
  error: string | null
  memory_status: 'pending' | 'staged' | 'appended' | 'failed'
  memory_error: string | null
  memory_entry_at: string | null
  started_at: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
}

export type AutomationRun = {
  id: string
  automation_id: string
  automation_name: string | null
  user_id: string
  trigger: 'scheduled' | 'manual'
  status: AutomationRunStatus
  scheduled_for: string | null
  reviewed_at: string | null
  error: string | null
  attempts: AutomationAttempt[]
  attempt_count: number
  coalesced_count: number
  created_at: string
  updated_at: string
}

export type AutomationMemory = {
  automation_id: string
  content: string
}

export type AutomationUpsertInput = {
  name: string
  instruction: string
  schedule: AutomationSchedule
  execution_config: AutomationExecutionConfig
  grants: AutomationGrant[]
}

export type AutomationGrantInferenceInput = {
  instruction: string
  enabled_tool_names: string[]
}

export type AutomationGrantInference = {
  grants: AutomationGrant[]
  requires_confirmation: boolean
}

export type AutomationSkill = {
  id: string
  display_name: string
  description: string
  allowed_tools: string[]
}

export type AutomationToolCapability = {
  name: string
  display_name: string
  description: string
  group: string
  is_read_only: boolean
  requires_user_interaction: boolean
  is_executable: boolean
}
