import { customFetch } from '@/shared/api'
import {
  countUnreadAutomationRunsAutomationRunsUnreadCountGetResponse,
  getAutomationAutomationsAutomationIdGetResponse,
  getAutomationMemoryAutomationsAutomationIdMemoryGetResponse,
  getAutomationToolsCatalogAutomationsToolsCatalogGetResponse,
  getSkillsCatalogAgentsSkillsCatalogGetResponse,
  improveAutomationInstructionAutomationsInstructionsImprovePostResponse,
  listAutomationRunsAutomationsAutomationIdRunsGetResponse,
  listAutomationsAutomationsGetResponse,
  markAutomationRunReviewedAutomationRunsRunIdMarkReviewedPostResponse,
  resetAutomationMemoryAutomationsAutomationIdMemoryResetPostResponse,
  updateAutomationAutomationsAutomationIdPatchResponse,
} from '@/shared/api/generated/zod'
import type { z } from 'zod'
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
  AutomationTriggerEvidence,
  AutomationTriggers,
  AutomationUpsertInput,
} from './types'

const AUTOMATIONS_BASE = '/automations'

type ParsedAutomation = z.infer<typeof getAutomationAutomationsAutomationIdGetResponse>
type ParsedAutomationRun = z.infer<
  typeof listAutomationRunsAutomationsAutomationIdRunsGetResponse
>['runs'][number]
type ParsedAutomationAttempt = NonNullable<ParsedAutomationRun['attempts']>[number]
type ParsedAutomationRunResult = NonNullable<ParsedAutomationRun['result']>
type ParsedAutomationTriggerEvidence = NonNullable<
  ParsedAutomationRun['trigger_evidence_snapshot']
>[number]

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

function asString(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function asNullableString(value: unknown): string | null {
  return typeof value === 'string' && value ? value : null
}

function asStringArray(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter((item): item is string => typeof item === 'string')
    : []
}

type AutomationDerivationInput = NonNullable<
  AutomationTriggerEvidence['derivation']
>['inputs'][number]

const DERIVATION_ALIAS_PATTERN = /^e_[a-f0-9]{20}$/

function normalizeDerivationInput(value: unknown): AutomationDerivationInput {
  const raw = asRecord(value)
  if (Object.keys(raw).some((key) => key !== 'locator' && key !== 'alias')) {
    throw new Error('Automation run contains an invalid evidence derivation')
  }
  const locator = asNullableString(raw.locator)?.trim() || null
  const alias = asNullableString(raw.alias)?.trim() || null
  if ((locator === null) === (alias === null) || (alias && !DERIVATION_ALIAS_PATTERN.test(alias))) {
    throw new Error('Automation run contains an invalid evidence derivation')
  }
  return locator ? { locator } : { alias }
}

function normalizeDerivation(
  value: unknown
): NonNullable<AutomationTriggerEvidence['derivation']> | null {
  if (value == null) return null
  const raw = asRecord(value)
  const expression = asString(raw.expression)
  const evaluatorVersion = asString(raw.evaluator_version)
  if (!expression || !evaluatorVersion || !Array.isArray(raw.inputs) || raw.inputs.length === 0) {
    throw new Error('Automation run contains an invalid evidence derivation')
  }
  return {
    expression,
    evaluator_version: evaluatorVersion,
    inputs: raw.inputs.map(normalizeDerivationInput),
  }
}

function normalizeUnresolvedDerivation(
  value: unknown
): NonNullable<AutomationTriggerEvidence['unresolved_derivation']> | null {
  if (value == null) return null
  const raw = asRecord(value)
  const expression = asString(raw.expression)
  const evaluatorVersion = asString(raw.evaluator_version)
  const unresolvedReason = raw.unresolved_reason
  if (
    !expression ||
    !evaluatorVersion ||
    (unresolvedReason != null && unresolvedReason !== 'input_evidence_not_materialized')
  ) {
    throw new Error('Automation run contains an invalid unresolved evidence derivation')
  }
  return {
    expression,
    evaluator_version: evaluatorVersion,
    input_names: asStringArray(raw.input_names),
    ...(unresolvedReason ? { unresolved_reason: unresolvedReason } : {}),
  }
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
    reviewed_at: raw.reviewed_at,
    error: raw.error,
    attempts: (raw.attempts ?? []).map(normalizeAutomationAttempt),
    attempt_count: raw.attempt_count,
    coalesced_count: raw.coalesced_count,
    trigger_evidence_snapshot: (raw.trigger_evidence_snapshot ?? []).map(normalizeTriggerEvidence),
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

function normalizeTriggerEvidence(raw: ParsedAutomationTriggerEvidence): AutomationTriggerEvidence {
  return {
    ...raw,
    derivation: normalizeDerivation(raw.derivation),
    unresolved_derivation: normalizeUnresolvedDerivation(raw.unresolved_derivation),
  }
}

export async function listAutomations(): Promise<Automation[]> {
  const raw = await customFetch<unknown>(AUTOMATIONS_BASE, { method: 'GET' })
  const response = listAutomationsAutomationsGetResponse.parse(raw)
  return response.automations.map(normalizeAutomation)
}

export async function getAutomation(automationId: string): Promise<Automation> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}`,
    { method: 'GET' }
  )
  return normalizeAutomation(getAutomationAutomationsAutomationIdGetResponse.parse(raw))
}

export async function improveAutomationInstruction(
  input: AutomationInstructionImproveInput
): Promise<string> {
  const raw = improveAutomationInstructionAutomationsInstructionsImprovePostResponse.parse(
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

export async function listAutomationRuns(automationId: string): Promise<AutomationRun[]> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/runs`,
    { method: 'GET' }
  )
  const response = listAutomationRunsAutomationsAutomationIdRunsGetResponse.parse(raw)
  return response.runs.map(normalizeAutomationRun)
}

export async function getAutomationMemory(automationId: string): Promise<AutomationMemory> {
  const raw = getAutomationMemoryAutomationsAutomationIdMemoryGetResponse.parse(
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
  const raw = resetAutomationMemoryAutomationsAutomationIdMemoryResetPostResponse.parse(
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
  return normalizeAutomation(getAutomationAutomationsAutomationIdGetResponse.parse(raw))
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
  return normalizeAutomation(updateAutomationAutomationsAutomationIdPatchResponse.parse(raw))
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

export async function getUnreadAutomationRunCount(): Promise<number> {
  const raw = countUnreadAutomationRunsAutomationRunsUnreadCountGetResponse.parse(
    await customFetch<unknown>('/automation-runs/unread-count', { method: 'GET' })
  )
  const count = raw.count
  if (!Number.isInteger(count) || count < 0) {
    throw new Error('Automation unread count is invalid')
  }
  return count
}

export async function markAutomationRunReviewed(runId: string): Promise<AutomationRun> {
  const raw = await customFetch<unknown>(
    `/automation-runs/${encodeURIComponent(runId)}/mark-reviewed`,
    { method: 'POST' }
  )
  return normalizeAutomationRun(
    markAutomationRunReviewedAutomationRunsRunIdMarkReviewedPostResponse.parse(raw)
  )
}

export async function markAllAutomationRunsReviewed(automationId: string): Promise<void> {
  // The canonical list endpoint returns the entire history, without pagination.
  const unread = (await listAutomationRuns(automationId)).filter((run) => !run.reviewed_at)
  let failed = 0
  for (let offset = 0; offset < unread.length; offset += 4) {
    const results = await Promise.allSettled(
      unread.slice(offset, offset + 4).map((run) => markAutomationRunReviewed(run.id))
    )
    failed += results.filter(
      (result) => result.status === 'rejected' || !result.value.reviewed_at
    ).length
  }
  if (failed) {
    throw new Error(`${failed} run(s) could not be marked as read. Please try again.`)
  }
}

export async function listAutomationSkills(): Promise<AutomationSkill[]> {
  const raw = await customFetch<unknown>('/agents/skills/catalog', { method: 'GET' })
  const response = getSkillsCatalogAgentsSkillsCatalogGetResponse.parse(raw)
  return response.items.map((item) => ({
    id: item.id,
    display_name: item.display_name,
    description: item.description ?? '',
    allowed_tools: item.allowed_tools ?? [],
  }))
}

export async function listAutomationToolCapabilities(): Promise<AutomationToolCapability[]> {
  const raw = await customFetch<unknown>(`${AUTOMATIONS_BASE}/tools/catalog`, { method: 'GET' })
  const response = getAutomationToolsCatalogAutomationsToolsCatalogGetResponse.parse(raw)
  return response.items
}
