import { customFetch } from '@/shared/api'
import {
  CountUnreadAutomationRunsAutomationRunsUnreadCountGetResponse,
  GetAutomationAutomationsAutomationIdGetResponse,
  GetAutomationMemoryAutomationsAutomationIdMemoryGetResponse,
  GetAutomationToolsCatalogAutomationsToolsCatalogGetResponse,
  GetSkillsCatalogAgentsSkillsCatalogGetResponse,
  ImproveAutomationInstructionAutomationsInstructionsImprovePostResponse,
  ListAutomationRunsAutomationsAutomationIdRunsGetResponse,
  ListAutomationsAutomationsGetResponse,
  ResetAutomationMemoryAutomationsAutomationIdMemoryResetPostResponse,
  UpdateSessionReadStateAgentsSessionsSessionIdReadStatePutResponse,
  UpdateAutomationAutomationsAutomationIdPatchResponse,
} from '@/shared/api/generated/zod'
import { z } from 'zod'
import type {
  Automation,
  AutomationAttempt,
  AutomationExecutionConfig,
  AutomationGrant,
  AutomationMemory,
  AutomationMeta,
  AutomationRun,
  AutomationRunResult,
  AutomationSkill,
  AutomationToolCapability,
  AutomationTriggers,
  AutomationUpsertInput,
} from './types'

const AUTOMATIONS_BASE = '/automations'
const AutomationOverviewSchema = z.object({
  automations: ListAutomationsAutomationsGetResponse.shape.automations,
  runs: ListAutomationRunsAutomationsAutomationIdRunsGetResponse.shape.runs,
})

type ParsedAutomation = z.infer<typeof GetAutomationAutomationsAutomationIdGetResponse>
type ParsedAutomationRun = z.infer<
  typeof ListAutomationRunsAutomationsAutomationIdRunsGetResponse
>['runs'][number]
type ParsedAutomationAttempt = NonNullable<ParsedAutomationRun['attempts']>[number]
type ParsedAutomationRunResult = NonNullable<ParsedAutomationRun['result']>

export type AutomationInstructionImproveInput = {
  instruction: string
  model_mode: string
  enabled_tool_names: string[]
  skill_ids: string[]
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value)
}

function asRecord(value: unknown): Record<string, unknown> {
  return isRecord(value) ? value : {}
}

function normalizeTriggers(value: unknown): AutomationTriggers {
  const raw = asRecord(value)
  const root = asRecord(raw.root)
  if (raw.version === 1 && Object.keys(root).length > 0) {
    return { version: 1, root: root as AutomationTriggers['root'] }
  }
  throw new Error('Automation response is missing a valid trigger expression')
}

function normalizeExecutionConfig(
  raw: ParsedAutomation['execution_config']
): AutomationExecutionConfig {
  return {
    provider: raw.provider ?? null,
    model: raw.model ?? null,
    options: raw.options ?? {},
    web_search: raw.web_search ?? false,
    skill_ids: raw.skill_ids ?? [],
    enabled_tool_names: raw.enabled_tool_names ?? [],
  }
}

function normalizeAutomationMeta(raw: ParsedAutomation['meta']): AutomationMeta {
  const avatar = raw?.avatar
  if (!avatar) return { avatar: null }
  return {
    avatar: {
      variant: 'marble',
      seed: avatar.seed,
      colors: avatar.colors.map((color) => color.toUpperCase()),
    },
  }
}

function normalizeGrant(raw: ParsedAutomation['grants'][number]): AutomationGrant {
  return {
    tool_name: raw.tool_name,
    actions: ['invoke'],
    scope: raw.scope ?? {},
  }
}

function normalizeAutomation(raw: ParsedAutomation): Automation {
  return {
    id: raw.id,
    user_id: raw.user_id,
    name: raw.name,
    instruction: raw.instruction,
    meta: normalizeAutomationMeta(raw.meta),
    status: raw.status,
    triggers: normalizeTriggers(raw.triggers),
    trigger_summary: raw.trigger_summary,
    execution_config: normalizeExecutionConfig(raw.execution_config),
    grants: raw.grants.map(normalizeGrant),
    version: raw.version,
    next_run_at: raw.next_run_at,
    consecutive_failures: raw.consecutive_failures,
    pause_reason: raw.pause_reason,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  }
}

function normalizeAutomationAttempt(raw: ParsedAutomationAttempt): AutomationAttempt {
  return {
    ...raw,
  }
}

function normalizeAutomationRun(raw: ParsedAutomationRun): AutomationRun {
  const result = normalizeAutomationRunResult(raw.result ?? null)
  return {
    id: raw.id,
    automation_id: raw.automation_id,
    user_id: raw.user_id,
    trigger: raw.trigger,
    status: raw.status,
    scheduled_for: raw.scheduled_for,
    read_state: raw.read_state,
    error: raw.error,
    attempts: (raw.attempts ?? []).map(normalizeAutomationAttempt),
    attempt_count: raw.attempt_count,
    coalesced_count: raw.coalesced_count,
    trigger_evidence_snapshot: (raw.trigger_evidence_snapshot ?? []),
    contributing_event_ids: raw.contributing_event_ids ?? [],
    result,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
  }
}

function normalizeAutomationRunResult(
  value: ParsedAutomationRunResult | null
): AutomationRunResult | null {
  if (value == null) return null
  const title = value.title?.trim() ?? null
  const summary = value.summary?.trim() ?? null
  if (
    value.schema_version !== 2 ||
    (title === null) !== (summary === null) ||
    (value.publication_availability === 'available') !== (title !== null) ||
    (value.publication_verification_status !== 'unavailable') !== (title !== null)
  ) {
    throw new Error('Automation run contains an invalid verified result')
  }
  return {
    ...value,
    schema_version: 2,
    title,
    summary,
  }
}

export async function listAutomations(): Promise<Automation[]> {
  const raw = await customFetch<unknown>(AUTOMATIONS_BASE, { method: 'GET' })
  const response = ListAutomationsAutomationsGetResponse.parse(raw)
  return response.automations.map(normalizeAutomation)
}

export async function getAutomation(automationId: string): Promise<Automation> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}`,
    { method: 'GET' }
  )
  return normalizeAutomation(GetAutomationAutomationsAutomationIdGetResponse.parse(raw))
}

export async function improveAutomationInstruction(
  input: AutomationInstructionImproveInput
): Promise<string> {
  const raw = ImproveAutomationInstructionAutomationsInstructionsImprovePostResponse.parse(
    await customFetch<unknown>(`${AUTOMATIONS_BASE}/instructions/improve`, {
      method: 'POST',
      body: input,
    })
  )
  const instruction = raw.instruction.trim()
  if (!instruction) {
    throw new Error('The Automation agent returned an empty instruction')
  }
  return instruction
}

export async function listAutomationRuns(automationId: string, runId?: string, signal?: AbortSignal): Promise<AutomationRun[]> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/runs${runId ? `?run_id=${encodeURIComponent(runId)}` : ''}`,
    { method: 'GET' },
    signal
  )
  const response = ListAutomationRunsAutomationsAutomationIdRunsGetResponse.parse(raw)
  return validatedAutomationRuns(response.runs)
}

function validatedAutomationRuns(runs: ParsedAutomationRun[]): AutomationRun[] {
  for (const run of runs) {
    for (const evidence of run.trigger_evidence_snapshot ?? []) {
      for (const input of evidence.derivation?.inputs ?? []) {
        if ((input.locator == null) === (input.alias == null)) {
          throw new Error('Derivation input requires exactly one locator or alias')
        }
      }
    }
  }
  return runs.map(normalizeAutomationRun)
}

export async function readAutomationOverview(signal?: AbortSignal) {
  const raw = await customFetch<unknown>(`${AUTOMATIONS_BASE}/overview`, { method: 'GET' }, signal)
  const response = AutomationOverviewSchema.parse(raw)
  return {
    automations: response.automations.map(normalizeAutomation),
    runs: validatedAutomationRuns(response.runs),
  }
}

export async function getAutomationMemory(automationId: string): Promise<AutomationMemory> {
  const raw = GetAutomationMemoryAutomationsAutomationIdMemoryGetResponse.parse(
    await customFetch<unknown>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/memory`, {
      method: 'GET',
    })
  )
  return {
    automation_id: raw.automation_id,
    content: raw.content,
  }
}

export async function resetAutomationMemory(automationId: string): Promise<AutomationMemory> {
  const raw = ResetAutomationMemoryAutomationsAutomationIdMemoryResetPostResponse.parse(
    await customFetch<unknown>(
      `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/memory/reset`,
      { method: 'POST' }
    )
  )
  return {
    automation_id: raw.automation_id,
    content: raw.content,
  }
}

export async function createAutomation(input: AutomationUpsertInput): Promise<Automation> {
  const raw = await customFetch<unknown>(AUTOMATIONS_BASE, { method: 'POST', body: input })
  return normalizeAutomation(GetAutomationAutomationsAutomationIdGetResponse.parse(raw))
}

export async function updateAutomation(
  automationId: string,
  input: AutomationUpsertInput
): Promise<Automation> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}`,
    {
      method: 'PATCH',
      body: input,
    }
  )
  return normalizeAutomation(UpdateAutomationAutomationsAutomationIdPatchResponse.parse(raw))
}

export async function deleteAutomation(automationId: string): Promise<void> {
  await customFetch<void>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}`, {
    method: 'DELETE',
  })
}

export async function runAutomationNow(automationId: string): Promise<void> {
  await customFetch<unknown>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/run-now`, {
    method: 'POST',
  })
}

export async function pauseAutomation(automationId: string): Promise<void> {
  await customFetch<unknown>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/pause`, {
    method: 'POST',
  })
}

export async function resumeAutomation(automationId: string): Promise<void> {
  await customFetch<unknown>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/resume`, {
    method: 'POST',
  })
}

export async function getUnreadAutomationRunCount() {
  return CountUnreadAutomationRunsAutomationRunsUnreadCountGetResponse.parse(
    await customFetch<unknown>('/automation-runs/unread-count', { method: 'GET' })
  )
}

export async function markAutomationRunsRead(runs: AutomationRun[]): Promise<void> {
  const unread = runs.flatMap((run) => (run.read_state?.is_unread ? [run.read_state] : []))
  let failed = 0
  for (let offset = 0; offset < unread.length; offset += 4) {
    const results = await Promise.allSettled(
      unread.slice(offset, offset + 4).map(async (state) => {
        const response = UpdateSessionReadStateAgentsSessionsSessionIdReadStatePutResponse.parse(
          await customFetch<unknown>(
            `/agents/sessions/${encodeURIComponent(state.session_id)}/read-state`,
            { method: 'PUT', body: { through_global_seq: state.latest_attention_global_seq } }
          )
        )
        // A newer event may remain unread; only this displayed snapshot was acknowledged.
        if (response.last_read_global_seq < state.latest_attention_global_seq) {
          throw new Error('Read cursor was not acknowledged')
        }
      })
    )
    failed += results.filter((result) => result.status === 'rejected').length
  }
  if (failed) {
    throw new Error(`${failed} run(s) could not be marked as read. Please try again.`)
  }
}

export async function listAutomationSkills(): Promise<AutomationSkill[]> {
  const raw = await customFetch<unknown>('/agents/skills/catalog', { method: 'GET' })
  const response = GetSkillsCatalogAgentsSkillsCatalogGetResponse.parse(raw)
  return response.items.map((item) => ({
    id: item.id,
    display_name: item.display_name,
    description: item.description ?? '',
    allowed_tools: item.allowed_tools ?? [],
  }))
}

export async function listAutomationToolCapabilities(): Promise<AutomationToolCapability[]> {
  const raw = await customFetch<unknown>(`${AUTOMATIONS_BASE}/tools/catalog`, { method: 'GET' })
  const response = GetAutomationToolsCatalogAutomationsToolsCatalogGetResponse.parse(raw)
  return response.items
}
