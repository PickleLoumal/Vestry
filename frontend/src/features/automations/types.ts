import type {
  AutomationRunResultResponse,
  AutomationToolCatalogItem,
  SessionReadStateResponse,
} from '@/shared/api/generated/model'
import type { ListAutomationRunsAutomationsAutomationIdRunsGetResponse } from '@/shared/api/generated/zod'
import type { z } from 'zod'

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

export type IntervalAutomationSchedule = {
  kind: 'interval'
  every: number
  unit: 'day' | 'week' | 'month'
  days_of_week?: number[] | null
  local_time: string
  anchor_date: string
  timezone: string
}

export type AutomationSchedule =
  | OnceAutomationSchedule
  | IntervalAutomationSchedule
  | CronAutomationSchedule

export type AutomationEventCondition = Record<string, unknown>

export type AutomationTriggerNode =
  | { kind: 'schedule'; schedule: AutomationSchedule }
  | {
      kind: 'event'
      event_type: string
      condition: AutomationEventCondition
      coalesce_seconds: number
    }
  | {
      op: 'and' | 'or'
      children: AutomationTriggerNode[]
      window_seconds?: number
    }

export type AutomationTriggers = {
  version: 1
  root: AutomationTriggerNode
}

export type AutomationExecutionConfig = {
  provider: string | null
  model: string | null
  options: Record<string, unknown>
  web_search: boolean
  skill_ids: string[]
  enabled_tool_names: string[]
}

export type AutomationAvatarDefinition = {
  variant: 'marble'
  seed: string
  colors: string[]
}

export type AutomationMeta = {
  avatar: AutomationAvatarDefinition | null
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
  meta: AutomationMeta
  status: AutomationStatus
  triggers: AutomationTriggers
  readonly trigger_summary: string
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

type ParsedAutomationRun = z.infer<
  typeof ListAutomationRunsAutomationsAutomationIdRunsGetResponse
>['runs'][number]

export type AutomationTriggerEvidence = NonNullable<
  ParsedAutomationRun['trigger_evidence_snapshot']
>[number]

export type AutomationRunResult = AutomationRunResultResponse

export type AutomationRun = {
  id: string
  automation_id: string
  user_id: string
  trigger: 'scheduled' | 'event' | 'manual'
  status: AutomationRunStatus
  scheduled_for: string | null
  read_state: SessionReadStateResponse | null
  error: string | null
  attempts: AutomationAttempt[]
  attempt_count: number
  coalesced_count: number
  trigger_evidence_snapshot: AutomationTriggerEvidence[]
  contributing_event_ids: string[]
  result: AutomationRunResult | null
  created_at: string
  updated_at: string
}

export type AutomationMemory = {
  automation_id: string
  content: string
}

export type AutomationRunPreview = AutomationRunResult

export type AutomationUpsertInput = {
  name: string
  instruction: string
  meta: AutomationMeta
  triggers: AutomationTriggers
  execution_config: Omit<AutomationExecutionConfig, 'provider' | 'model'> & {
    provider?: string | null
    model?: string | null
  }
}

export type AutomationSkill = {
  id: string
  display_name: string
  description: string
  allowed_tools: string[]
}

export type AutomationToolCapability = AutomationToolCatalogItem
