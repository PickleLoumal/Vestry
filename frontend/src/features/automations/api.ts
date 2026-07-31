import { customFetch } from '@/shared/api'
import type {
  Automation,
  AutomationAttempt,
  AutomationAvatarDefinition,
  AutomationExecutionConfig,
  AutomationGrant,
  AutomationMemory,
  AutomationMeta,
  AutomationRun,
  AutomationRunResult,
  AutomationRunStatus,
  AutomationSkill,
  AutomationStatus,
  AutomationToolCapability,
  AutomationTriggerEvidence,
  AutomationTriggers,
  AutomationUpsertInput,
} from './types'

const AUTOMATIONS_BASE = '/automations'

export type AutomationInstructionImproveInput = {
  instruction: string
  model_mode: string
  enabled_tool_names: string[]
  skill_ids: string[]
}
const EVIDENCE_SOURCES = new Set<AutomationTriggerEvidence['source']>([
  'quant',
  'calc',
  'scout',
  'ledger',
  'web',
  'user',
])
const EVIDENCE_KINDS = new Set<AutomationTriggerEvidence['kind']>([
  'metric',
  'price',
  'context',
  'ratio',
  'derived',
  'simulation',
  'observation',
])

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

function normalizeExecutionConfig(value: unknown): AutomationExecutionConfig {
  const raw = asRecord(value)
  return {
    provider: asNullableString(raw.provider),
    model: asNullableString(raw.model),
    options: asRecord(raw.options),
    web_search: Boolean(raw.web_search ?? raw.web_search_enabled),
    skill_ids: asStringArray(raw.skill_ids || raw.skills),
    enabled_tool_names: asStringArray(raw.enabled_tool_names || raw.enabled_tools || raw.tools),
  }
}

function normalizeAutomationMeta(value: unknown): AutomationMeta {
  const raw = asRecord(value)
  const avatarRaw = asRecord(raw.avatar)
  const colors = asStringArray(avatarRaw.colors)
    .map((color) => color.toUpperCase())
    .filter((color) => /^#[0-9A-F]{6}$/.test(color))
  const avatar: AutomationAvatarDefinition | null =
    avatarRaw.variant === 'marble' &&
    Boolean(asString(avatarRaw.seed)) &&
    colors.length >= 3 &&
    colors.length <= 6
      ? {
          variant: 'marble',
          seed: asString(avatarRaw.seed),
          colors,
        }
      : null
  return {
    avatar,
  }
}

function normalizeGrant(value: unknown): AutomationGrant | null {
  const raw = asRecord(value)
  const toolName = asString(raw.tool_name || raw.tool)
  if (!toolName) return null
  return {
    tool_name: toolName,
    actions: ['invoke'],
    scope: asRecord(raw.scope || raw.resource_scope || raw.constraints),
  }
}

function normalizeGrants(value: unknown): AutomationGrant[] {
  if (!Array.isArray(value)) return []
  return value.map(normalizeGrant).filter((grant): grant is AutomationGrant => grant !== null)
}

function normalizeAutomation(value: unknown): Automation {
  const raw = asRecord(value)
  const config = raw.execution_config ?? raw.config
  const statusRaw = asString(raw.status)
  const status: AutomationStatus =
    statusRaw === 'paused' || statusRaw === 'completed' ? statusRaw : 'active'
  return {
    id: asString(raw.id),
    user_id: asString(raw.user_id),
    name: asString(raw.name, 'Untitled automation'),
    instruction: asString(raw.instruction),
    meta: normalizeAutomationMeta(raw.meta),
    status,
    triggers: normalizeTriggers(raw.triggers),
    trigger_summary: asString(raw.trigger_summary),
    execution_config: normalizeExecutionConfig(config),
    grants: normalizeGrants(raw.grants),
    version: typeof raw.version === 'number' ? raw.version : 0,
    next_run_at: asNullableString(raw.next_run_at),
    consecutive_failures:
      typeof raw.consecutive_failures === 'number' ? raw.consecutive_failures : 0,
    pause_reason: asNullableString(raw.pause_reason),
    created_at: asString(raw.created_at),
    updated_at: asString(raw.updated_at),
  }
}

function normalizeAutomationAttempt(value: unknown): AutomationAttempt {
  const raw = asRecord(value)
  const status = asString(raw.status) as AutomationAttempt['status']
  const memoryStatus = asString(raw.memory_status, 'pending') as AutomationAttempt['memory_status']
  return {
    id: asString(raw.id),
    run_id: asString(raw.run_id),
    attempt_no: typeof raw.attempt_no === 'number' ? raw.attempt_no : 0,
    chat_run_id: asString(raw.chat_run_id),
    session_id: asString(raw.session_id),
    status,
    error: asNullableString(raw.error),
    memory_status: memoryStatus,
    memory_error: asNullableString(raw.memory_error),
    memory_entry_at: asNullableString(raw.memory_entry_at),
    started_at: asNullableString(raw.started_at),
    completed_at: asNullableString(raw.completed_at),
    created_at: asString(raw.created_at),
    updated_at: asString(raw.updated_at),
  }
}

function normalizeAutomationRun(value: unknown): AutomationRun {
  const raw = asRecord(value)
  const statusRaw = asString(raw.status)
  const allowedStatuses: AutomationRunStatus[] = [
    'queued',
    'running',
    'needs_approval',
    'succeeded',
    'failed',
    'cancelled',
  ]
  const status = allowedStatuses.includes(statusRaw as AutomationRunStatus)
    ? (statusRaw as AutomationRunStatus)
    : 'failed'
  const triggerRaw = asString(raw.trigger)
  const result = normalizeAutomationRunResult(raw.result)
  return {
    id: asString(raw.id),
    automation_id: asString(raw.automation_id),
    automation_name: asNullableString(raw.automation_name || raw.name),
    user_id: asString(raw.user_id),
    trigger: triggerRaw === 'manual' || triggerRaw === 'event' ? triggerRaw : 'scheduled',
    status,
    scheduled_for: asNullableString(raw.scheduled_for || raw.scheduled_at),
    reviewed_at: asNullableString(raw.reviewed_at),
    error: asNullableString(raw.error),
    attempts: Array.isArray(raw.attempts) ? raw.attempts.map(normalizeAutomationAttempt) : [],
    attempt_count: typeof raw.attempt_count === 'number' ? raw.attempt_count : 0,
    coalesced_count: typeof raw.coalesced_count === 'number' ? raw.coalesced_count : 0,
    trigger_evidence_snapshot: listPayload(raw.trigger_evidence_snapshot, []).map(
      normalizeTriggerEvidence
    ),
    contributing_event_ids: asStringArray(raw.contributing_event_ids),
    result,
    created_at: asString(raw.created_at),
    updated_at: asString(raw.updated_at),
  }
}

function normalizeAutomationRunResult(value: unknown): AutomationRunResult | null {
  if (value == null) return null
  const raw = asRecord(value)
  const title = asString(raw.title).trim()
  const summary = asString(raw.summary).trim()
  const fullText = asString(raw.full_text).trim()
  const documentId = asString(raw.document_id).trim()
  const documentDigest = asString(raw.document_digest).trim()
  if (
    raw.schema_version !== 1 ||
    !title ||
    title.length > 120 ||
    !summary ||
    summary.length > 2_000 ||
    !fullText ||
    !documentId ||
    documentDigest.length !== 64 ||
    raw.source !== 'answer_document_extract' ||
    raw.verified !== true
  ) {
    throw new Error('Automation run contains an invalid verified result')
  }
  return {
    schema_version: 1,
    title,
    summary,
    full_text: fullText,
    document_id: documentId,
    document_digest: documentDigest,
    source: 'answer_document_extract',
    verified: true,
  }
}

function normalizeTriggerEvidence(value: unknown): AutomationTriggerEvidence {
  const raw = asRecord(value)
  const source = asString(raw.source)
  const kind = asString(raw.kind)
  const label = asString(raw.label)
  const displayValue = asString(raw.display_value)
  const locator = asString(raw.locator)
  if (
    !EVIDENCE_SOURCES.has(source as AutomationTriggerEvidence['source']) ||
    !EVIDENCE_KINDS.has(kind as AutomationTriggerEvidence['kind']) ||
    !label ||
    !displayValue ||
    !locator
  ) {
    throw new Error('Automation run contains invalid trigger evidence')
  }
  return {
    source: source as AutomationTriggerEvidence['source'],
    kind: kind as AutomationTriggerEvidence['kind'],
    label,
    display_value: displayValue,
    locator,
    numeric_value: asNullableString(raw.numeric_value),
    unit: asNullableString(raw.unit),
    currency: asNullableString(raw.currency),
    scope: asNullableString(raw.scope),
    api_endpoint: asNullableString(raw.api_endpoint),
    raw_fields: raw.raw_fields ?? null,
    url: asNullableString(raw.url),
    calculation_method: asNullableString(raw.calculation_method),
    group: asNullableString(raw.group),
    captured_at: asNullableString(raw.captured_at),
    query_timestamp: asNullableString(raw.query_timestamp),
    confidence: typeof raw.confidence === 'number' ? raw.confidence : null,
    metadata: isRecord(raw.metadata) ? raw.metadata : null,
    temporal_scope: asNullableString(raw.temporal_scope),
    entity_scope: asNullableString(raw.entity_scope),
    aggregation: asNullableString(raw.aggregation),
    scenario_id: asNullableString(raw.scenario_id),
    per_unit: asNullableString(raw.per_unit),
    measure: asNullableString(raw.measure),
    derivation: normalizeDerivation(raw.derivation),
    unresolved_derivation: normalizeUnresolvedDerivation(raw.unresolved_derivation),
  }
}

function listPayload(value: unknown, keys: string[]): unknown[] {
  if (Array.isArray(value)) return value
  const raw = asRecord(value)
  for (const key of keys) {
    if (Array.isArray(raw[key])) return raw[key]
  }
  return []
}

export async function listAutomations(): Promise<Automation[]> {
  const raw = await customFetch<unknown>(AUTOMATIONS_BASE, { method: 'GET' })
  return listPayload(raw, ['items', 'automations']).map(normalizeAutomation)
}

export async function getAutomation(automationId: string): Promise<Automation> {
  const raw = await customFetch<unknown>(
    `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}`,
    { method: 'GET' }
  )
  return normalizeAutomation(raw)
}

export async function improveAutomationInstruction(
  input: AutomationInstructionImproveInput
): Promise<string> {
  const raw = asRecord(
    await customFetch<unknown>(`${AUTOMATIONS_BASE}/instructions/improve`, {
      method: 'POST',
      body: input,
    })
  )
  const instruction = asString(raw.instruction).trim()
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
  return listPayload(raw, ['items', 'runs']).map(normalizeAutomationRun)
}

export async function getAutomationMemory(automationId: string): Promise<AutomationMemory> {
  const raw = asRecord(
    await customFetch<unknown>(`${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/memory`, {
      method: 'GET',
    })
  )
  return {
    automation_id: asString(raw.automation_id, automationId),
    content: asString(raw.content),
  }
}

export async function resetAutomationMemory(automationId: string): Promise<AutomationMemory> {
  const raw = asRecord(
    await customFetch<unknown>(
      `${AUTOMATIONS_BASE}/${encodeURIComponent(automationId)}/memory/reset`,
      { method: 'POST' }
    )
  )
  return {
    automation_id: asString(raw.automation_id, automationId),
    content: asString(raw.content),
  }
}

export async function createAutomation(input: AutomationUpsertInput): Promise<Automation> {
  const raw = await customFetch<unknown>(AUTOMATIONS_BASE, { method: 'POST', body: input })
  return normalizeAutomation(raw)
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
  return normalizeAutomation(raw)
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
  const raw = asRecord(
    await customFetch<unknown>('/automation-runs/unread-count', { method: 'GET' })
  )
  return typeof raw.count === 'number' ? Math.max(0, raw.count) : 0
}

export async function markAutomationRunReviewed(runId: string): Promise<void> {
  await customFetch<unknown>(`/automation-runs/${encodeURIComponent(runId)}/mark-reviewed`, {
    method: 'POST',
  })
}

export async function listAutomationSkills(): Promise<AutomationSkill[]> {
  const raw = await customFetch<unknown>('/agents/skills/catalog', { method: 'GET' })
  return listPayload(raw, ['items'])
    .map(asRecord)
    .map((item) => ({
      id: asString(item.id),
      display_name: asString(item.display_name || item.name || item.id),
      description: asString(item.description || item.when_to_use),
      allowed_tools: asStringArray(item.allowed_tools),
    }))
    .filter((item) => Boolean(item.id))
}

export async function listAutomationToolCapabilities(): Promise<AutomationToolCapability[]> {
  const raw = await customFetch<unknown>(`${AUTOMATIONS_BASE}/tools/catalog`, { method: 'GET' })
  return listPayload(raw, ['items'])
    .map(asRecord)
    .map((item) => ({
      name: asString(item.name),
      display_name: asString(item.display_name || item.name),
      description: asString(item.description),
      group: asString(item.group, 'Other'),
      is_read_only: Boolean(item.is_read_only),
      requires_user_interaction: Boolean(item.requires_user_interaction),
      is_executable: Boolean(item.is_executable),
    }))
    .filter((item) => Boolean(item.name))
}

export { normalizeAutomation, normalizeAutomationAttempt, normalizeAutomationRun }
