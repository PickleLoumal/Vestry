import type { ReasoningDeltaEvent, ReasoningEvent } from '@/shared/api/sse'
import {
  type AnalysisPart,
  type ArtifactPayload,
  type EvidencePayload,
  type EvidenceRecord,
  type FactRow,
  type LogChunk,
  type ProposalGroupPayload,
  type ProvenanceRecord,
  type RunCompletedEvent,
  type RuntimeStreamEvent,
  type SourceRow,
  type ToolPermissionRequestEvent,
  type ToolPermissionResolvedEvent,
  type ToolResultEvent,
  type UsageSummary,
  type VerifiedClaim,
  normalizeToolDisplay,
  parseProposalGroupFromToolOutput,
  parseProposalGroupPayload,
} from '@/shared/api/streaming'
import type { ChatMention } from './mentions/types'
import type { ProposalGroupView } from './proposals/types'
import type {
  ChatMessage,
  ReasoningDeltaEvent as InternalReasoningDeltaEvent,
  RunTimelineItem,
  ThinkingTimelineEvent,
  ToolPermissionState,
} from './types'
import { getTimeCode } from './utils'

/** Maximum thinking steps to retain (prevents memory issues in long conversations) */
export const MAX_THINKING_STEPS = 200

/** Throttle interval for UI updates during streaming (milliseconds) */
export const THROTTLE_INTERVAL_MS = 50

/** Persist last active session between refreshes */
export const SESSION_STORAGE_KEY = 'vestry_active_session'
export const MODEL_STORAGE_KEY = 'vestry_model'

export const scopedChatStorageKey = (baseKey: string, userId: string | null | undefined): string =>
  userId ? `${baseKey}:${userId}` : baseKey

export interface SessionHistoryItem {
  id: string
  query: string
  created_at: string
  stream_version?: string | null
  interaction_kind?: string | null
  interaction_metadata?: Record<string, unknown> | null
  success?: boolean | null
  thinking_steps?: unknown
  thinking_start_ms?: number
  markdown?: string | null
  response_summary?: string | null
  reasoning_text?: string | null
  source_urls?: string[] | null
  sources?: SourceRow[] | null
  artifacts?: ArtifactPayload[] | null
  proposal_groups?: unknown
  tool_permissions?: unknown
  usage?: UsageSummary | null
  duration_ms?: number | null
  references?: ChatMessage['references'] | null
  formulas?: ChatMessage['formulas'] | null
  parts?: unknown
  facts?: FactRow[] | null
  verified_claims?: VerifiedClaim[] | null
  formula_fact_ids?: ChatMessage['formulaFactIds'] | null
  feedback_vote?: 1 | -1 | null
}

export const isAbortError = (error: unknown): boolean => {
  if (error instanceof DOMException) {
    return error.name === 'AbortError'
  }
  return error instanceof Error && error.name === 'AbortError'
}

export const getStorageItem = (key: string): string | null => {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export const setStorageItem = (key: string, value: string): void => {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Ignore storage errors (private mode, disabled storage).
  }
}

/** Max fact rows to mirror into each completed-tool row for the thinking panel */
const TOOL_RESULT_PREVIEW_LIMIT = 28
const FACT_SOURCE_VALUES = new Set<FactRow['source']>(['quant', 'calc', 'scout'])
const FACT_KIND_VALUES = new Set<FactRow['kind']>([
  'metric',
  'price',
  'ratio',
  'cashflow',
  'simulation',
  'derived',
])
const FACT_SCOPE_VALUES = new Set<FactRow['fact_scope']>([
  'user_financial',
  'external_market',
  'derived',
])

export function indicatorValuesFromToolEvidence(evidence: unknown): Array<{
  indicator: string
  value: string
  currency?: string
  group: string | null
  metadata?: Record<string, unknown>
}> {
  if (!Array.isArray(evidence)) {
    return []
  }
  return evidence
    .filter(
      (e): e is Record<string, unknown> => Boolean(e) && typeof e === 'object' && !Array.isArray(e)
    )
    .filter((e) => typeof e.label === 'string' && typeof e.display_value === 'string')
    .sort((a, b) => {
      const da = typeof a.display_order === 'number' ? a.display_order : 10_000
      const db = typeof b.display_order === 'number' ? b.display_order : 10_000
      return da - db
    })
    .slice(0, TOOL_RESULT_PREVIEW_LIMIT)
    .map((e) => {
      const g = e.group
      const group = typeof g === 'string' && g.trim() ? g.trim() : null
      const rawMetadata = isPlainRecord(e.metadata) ? e.metadata : null
      const rawCurrency = typeof e.currency === 'string' ? e.currency.trim() : ''
      const metadataCurrency =
        typeof rawMetadata?.currency === 'string' ? rawMetadata.currency.trim() : ''
      const currency = rawCurrency || metadataCurrency || null
      const metadata = displayMetadataFromEvidenceMetadata(rawMetadata)
      return {
        indicator: e.label as string,
        value: e.display_value as string,
        ...(currency ? { currency } : {}),
        group,
        ...(metadata ? { metadata } : {}),
      }
    })
}

export function metadataForToolEnd(raw: Record<string, unknown>): Record<string, unknown> {
  const toolName = raw.tool_name
  if (typeof toolName !== 'string') {
    return {}
  }
  const evidence = raw.evidence
  const indicators = indicatorValuesFromToolEvidence(evidence)
  const meta: Record<string, unknown> = {
    tool: toolName,
    call_id: raw.call_id,
    duration_ms: raw.duration_ms,
    evidence_count: Array.isArray(evidence) ? evidence.length : 0,
  }
  if (typeof raw.summary === 'string' && raw.summary.trim()) {
    meta.summary = raw.summary.trim()
  }
  if (indicators.length > 0) {
    meta.indicator_values = indicators
  }
  return meta
}

const humanizeRuntimeLabel = (value: string): string =>
  value.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim()

const isNonEmptyString = (value: unknown): value is string =>
  typeof value === 'string' && value.trim().length > 0

const runtimeSourceUrlFromProvenance = (
  provenance: Pick<ProvenanceRecord, 'locator'> | null | undefined
): string | null => {
  const uri = provenance?.locator?.uri
  if (!isNonEmptyString(uri)) {
    return null
  }
  return uri.startsWith('http://') || uri.startsWith('https://') ? uri : null
}

const isPlainRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const runtimeDisplayLabel = (display: unknown, fallback: string): string =>
  normalizeToolDisplay(display)?.label ?? fallback

const stringFromUnknownRecord = (
  record: Record<string, unknown> | null | undefined,
  key: string
): string | null => {
  const value = record?.[key]
  return isNonEmptyString(value) ? value.trim() : null
}

const rememberToolSavedSummary = (
  toolName: string,
  output: Record<string, unknown> | null
): string | null => {
  if (toolName !== 'remember' || output?.ok !== true) {
    return null
  }
  const title = stringFromUnknownRecord(output, 'title')
  return title ? `Saved ${title}` : null
}

const USER_HIDDEN_SKILL_IDS = new Set(['fact-citation'])

const isUserHiddenSkillId = (skillId: string): boolean => USER_HIDDEN_SKILL_IDS.has(skillId.trim())

const numberFromUnknownRecord = (
  record: Record<string, unknown> | null | undefined,
  key: string
): number | null => {
  const value = record?.[key]
  return typeof value === 'number' ? value : null
}

const positiveNumberFromUnknown = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null

const FACT_EVIDENCE_RESERVED_METADATA_KEYS = new Set([
  'tool_name',
  'display_value',
  'unit',
  'currency',
  'query_timestamp',
  'api_endpoint',
  'field_path',
  'raw_fields',
  'url',
  'calculation_method',
  'source',
  'fact_kind',
  'fact_scope',
  'group',
  'display_order',
])

const displayMetadataFromEvidenceMetadata = (
  metadata: Record<string, unknown> | null
): Record<string, unknown> | null => {
  if (!metadata) {
    return null
  }

  const nested = metadata.metadata
  if (isPlainRecord(nested)) {
    return nested
  }

  const displayMetadata = Object.fromEntries(
    Object.entries(metadata).filter(([key, value]) => {
      if (FACT_EVIDENCE_RESERVED_METADATA_KEYS.has(key)) {
        return false
      }
      return value !== null && value !== undefined
    })
  )
  return Object.keys(displayMetadata).length > 0 ? displayMetadata : null
}

const cleanDisplayMetadata = (raw: Record<string, unknown>): Record<string, unknown> | null => {
  const cleaned = Object.fromEntries(
    Object.entries(raw).filter(([, value]) => value !== null && value !== undefined && value !== '')
  )
  return Object.keys(cleaned).length > 0 ? cleaned : null
}

const currencyTotalIndexFromFieldPath = (fieldPath: string | null): number | null => {
  const match = fieldPath?.match(/^currency_totals\.(\d+)\.amount$/)
  if (!match) {
    return null
  }
  const index = Number.parseInt(match[1], 10)
  return Number.isInteger(index) && index >= 0 ? index : null
}

const recentSpendingSummaryMetadataFromToolOutput = (
  toolOutput: unknown,
  context: {
    currency: string | null
    fieldPath: string | null
    group: string | null
  }
): Record<string, unknown> | null => {
  const { currency, fieldPath, group } = context
  const isSummary =
    group === 'recent_spending_summary' || Boolean(fieldPath?.startsWith('currency_totals.'))
  if (!isSummary || !isPlainRecord(toolOutput)) {
    return null
  }

  const totals = Array.isArray(toolOutput.currency_totals) ? toolOutput.currency_totals : []
  const indexedTotal = currencyTotalIndexFromFieldPath(fieldPath)
  const totalFromPath = indexedTotal !== null ? totals[indexedTotal] : null
  const total =
    (isPlainRecord(totalFromPath) ? totalFromPath : null) ??
    totals.find(
      (candidate): candidate is Record<string, unknown> =>
        isPlainRecord(candidate) &&
        (!currency || stringFromUnknownRecord(candidate, 'currency') === currency)
    ) ??
    null

  const period = isPlainRecord(toolOutput.period) ? toolOutput.period : null
  const match = isPlainRecord(toolOutput.match) ? toolOutput.match : null
  const summaryCurrency = stringFromUnknownRecord(total, 'currency') ?? currency

  return cleanDisplayMetadata({
    metric_type: 'recent_spending_total',
    currency: summaryCurrency,
    transaction_count: numberFromUnknownRecord(total, 'count'),
    period_mode: stringFromUnknownRecord(period, 'mode'),
    period_start_date: stringFromUnknownRecord(period, 'start_date'),
    period_end_date: stringFromUnknownRecord(period, 'end_date'),
    timezone: stringFromUnknownRecord(period, 'timezone'),
    match_query: stringFromUnknownRecord(match, 'query'),
    matched_count: numberFromUnknownRecord(match, 'matched_count'),
  })
}

const durationMsFromRunCompletedHistory = (thinkingSteps: unknown): number | null => {
  if (!Array.isArray(thinkingSteps)) {
    return null
  }

  for (let index = thinkingSteps.length - 1; index >= 0; index -= 1) {
    const raw = thinkingSteps[index]
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
      continue
    }
    const record = raw as Record<string, unknown>
    if (record.event !== 'run_completed') {
      continue
    }
    const output = record.output
    if (!output || typeof output !== 'object' || Array.isArray(output)) {
      continue
    }
    const durationMs = positiveNumberFromUnknown((output as Record<string, unknown>).duration_ms)
    if (durationMs !== null) {
      return durationMs
    }
  }

  return null
}

const stringArrayFromUnknownRecord = (
  record: Record<string, unknown> | null | undefined,
  key: string
): string[] | null => {
  const value = record?.[key]
  if (!Array.isArray(value)) {
    return null
  }

  const normalized = value.filter((entry): entry is string => isNonEmptyString(entry))
  return normalized.length > 0 ? normalized : null
}

const factSourceFromMetadata = (
  record: Record<string, unknown> | null | undefined,
  key = 'source'
): FactRow['source'] | null => {
  const value = stringFromUnknownRecord(record, key)
  return value && FACT_SOURCE_VALUES.has(value as FactRow['source'])
    ? (value as FactRow['source'])
    : null
}

const factKindFromMetadata = (
  record: Record<string, unknown> | null | undefined,
  key = 'fact_kind'
): FactRow['kind'] | null => {
  const value = stringFromUnknownRecord(record, key)
  return value && FACT_KIND_VALUES.has(value as FactRow['kind']) ? (value as FactRow['kind']) : null
}

const factScopeFromMetadata = (
  record: Record<string, unknown> | null | undefined,
  key = 'fact_scope'
): FactRow['fact_scope'] | null => {
  const value = stringFromUnknownRecord(record, key)
  return value && FACT_SCOPE_VALUES.has(value as FactRow['fact_scope'])
    ? (value as FactRow['fact_scope'])
    : null
}

const firstPrimitiveEntry = (
  value: unknown
): { key: string | null; value: string | number | boolean } | null => {
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return { key: null, value }
  }

  if (!isPlainRecord(value)) {
    return null
  }

  for (const [key, candidate] of Object.entries(value)) {
    if (
      typeof candidate === 'string' ||
      typeof candidate === 'number' ||
      typeof candidate === 'boolean'
    ) {
      return { key, value: candidate }
    }
  }

  return null
}

const runtimeSourceFromEvidence = (
  record: EvidenceRecord,
  provenance: ProvenanceRecord | null
): FactRow['source'] => {
  const metadata = isPlainRecord(record.metadata) ? record.metadata : null
  const explicit = factSourceFromMetadata(metadata)
  if (explicit) {
    return explicit
  }

  if (provenance?.source_kind === 'ledger') {
    return 'quant'
  }

  if (
    provenance?.source_kind === 'web' ||
    provenance?.source_kind === 'market' ||
    provenance?.source_kind === 'document'
  ) {
    return 'scout'
  }

  if (record.kind === 'metric') {
    return 'quant'
  }

  return 'calc'
}

const runtimeKindFromEvidence = (
  record: EvidenceRecord,
  provenance: ProvenanceRecord | null
): FactRow['kind'] => {
  const metadata = isPlainRecord(record.metadata) ? record.metadata : null
  const explicit = factKindFromMetadata(metadata)
  if (explicit) {
    return explicit
  }

  if (provenance?.source_kind === 'market') {
    return 'price'
  }

  switch (record.kind) {
    case 'metric':
      return 'metric'
    case 'calculation':
      return 'derived'
    default:
      return 'derived'
  }
}

const runtimeFactScopeFromEvidence = (
  record: EvidenceRecord,
  provenance: ProvenanceRecord | null
): FactRow['fact_scope'] => {
  const metadata = isPlainRecord(record.metadata) ? record.metadata : null
  const explicit = factScopeFromMetadata(metadata)
  if (explicit) {
    return explicit
  }

  if (provenance?.source_kind === 'ledger') {
    return 'user_financial'
  }

  if (
    provenance?.source_kind === 'web' ||
    provenance?.source_kind === 'market' ||
    provenance?.source_kind === 'document'
  ) {
    return 'external_market'
  }

  return 'derived'
}

const runtimeUrlFromEvidence = (
  record: EvidenceRecord,
  provenance: ProvenanceRecord | null
): string | null => {
  const metadata = isPlainRecord(record.metadata) ? record.metadata : null
  const explicit = stringFromUnknownRecord(metadata, 'url')
  if (explicit) {
    return explicit
  }
  return runtimeSourceUrlFromProvenance(provenance)
}

const runtimeNumericValueFromEvidence = (value: EvidenceRecord['value']): number | null => {
  if (typeof value === 'number') {
    return value
  }

  const primitive = firstPrimitiveEntry(value)
  return primitive && typeof primitive.value === 'number' ? primitive.value : null
}

const runtimeDisplayValueFromEvidence = (
  record: EvidenceRecord
): { displayValue: string; unit: string | null } => {
  const metadata = isPlainRecord(record.metadata) ? record.metadata : null
  const explicitDisplay = stringFromUnknownRecord(metadata, 'display_value')
  const metadataUnit = stringFromUnknownRecord(metadata, 'unit')
  if (explicitDisplay) {
    return { displayValue: explicitDisplay, unit: metadataUnit }
  }

  const primitive = firstPrimitiveEntry(record.value)
  if (!primitive) {
    return { displayValue: record.summary, unit: metadataUnit }
  }

  const primitiveValue = String(primitive.value)
  if (metadataUnit) {
    return {
      displayValue:
        typeof primitive.value === 'number' ? `${primitiveValue} ${metadataUnit}` : primitiveValue,
      unit: metadataUnit,
    }
  }

  if (primitive.key && typeof primitive.value === 'number') {
    return {
      displayValue: `${primitiveValue} ${humanizeRuntimeLabel(primitive.key)}`,
      unit: humanizeRuntimeLabel(primitive.key),
    }
  }

  return { displayValue: primitiveValue, unit: null }
}

const linkedRuntimeProvenance = (
  record: EvidenceRecord,
  provenanceIndex: Map<string, ProvenanceRecord>
): ProvenanceRecord | null => {
  for (const provenanceId of record.provenance_ids ?? []) {
    const linked = provenanceIndex.get(provenanceId)
    if (linked) {
      return linked
    }
  }

  return null
}

export const factRowsFromRuntimeRecords = (
  records: EvidenceRecord[] | null | undefined,
  provenance: ProvenanceRecord[] | null | undefined,
  options: {
    fallbackTimestamp?: string
    toolName?: string | null
    apiEndpoint?: string | null
    toolOutput?: unknown
  } = {}
): FactRow[] => {
  if (!Array.isArray(records) || records.length === 0) {
    return []
  }

  const provenanceIndex = new Map(
    (provenance ?? []).map((record) => [record.provenance_id, record] as const)
  )
  const fallbackTimestamp = options.fallbackTimestamp ?? new Date().toISOString()
  const rows: FactRow[] = []

  for (const [index, record] of records.entries()) {
    const metadata = isPlainRecord(record.metadata) ? record.metadata : null
    const linkedProvenance = linkedRuntimeProvenance(record, provenanceIndex)
    const { displayValue, unit } = runtimeDisplayValueFromEvidence(record)
    const fieldPath =
      stringFromUnknownRecord(metadata, 'field_path') ??
      stringFromUnknownRecord(linkedProvenance?.locator ?? null, 'path')
    const group = stringFromUnknownRecord(metadata, 'group')
    const currency = stringFromUnknownRecord(metadata, 'currency')
    const displayMetadata =
      displayMetadataFromEvidenceMetadata(metadata) ??
      recentSpendingSummaryMetadataFromToolOutput(options.toolOutput, {
        currency,
        fieldPath,
        group,
      })

    rows.push({
      id: record.record_id,
      source: runtimeSourceFromEvidence(record, linkedProvenance),
      kind: runtimeKindFromEvidence(record, linkedProvenance),
      label: record.label,
      numeric_value: runtimeNumericValueFromEvidence(record.value),
      display_value: displayValue,
      unit,
      currency,
      query_timestamp: stringFromUnknownRecord(metadata, 'query_timestamp') ?? fallbackTimestamp,
      tool_name:
        stringFromUnknownRecord(metadata, 'tool_name') ??
        (isNonEmptyString(options.toolName) ? options.toolName : null),
      api_endpoint:
        stringFromUnknownRecord(metadata, 'api_endpoint') ??
        (isNonEmptyString(options.apiEndpoint) ? options.apiEndpoint : null),
      field_path: fieldPath,
      raw_fields: stringArrayFromUnknownRecord(metadata, 'raw_fields'),
      url: runtimeUrlFromEvidence(record, linkedProvenance),
      calculation_method:
        stringFromUnknownRecord(metadata, 'calculation_method') ??
        (record.kind === 'calculation' ? record.summary : null),
      confidence: typeof record.confidence === 'number' ? record.confidence : null,
      fact_scope: runtimeFactScopeFromEvidence(record, linkedProvenance),
      group,
      metadata: displayMetadata,
      display_order: numberFromUnknownRecord(metadata, 'display_order') ?? index + 1,
    })
  }

  return rows
}

export const factRowsFromRuntimeEvidence = (
  evidence: EvidencePayload | null | undefined,
  options: {
    fallbackTimestamp?: string
    toolName?: string | null
    apiEndpoint?: string | null
    toolOutput?: unknown
  } = {}
): FactRow[] => factRowsFromRuntimeRecords(evidence?.records, evidence?.provenance, options)

type IndicatorValueProjection = {
  indicator: string
  value: string | number
  currency?: string
  group: string | null
  metadata?: Record<string, unknown>
}

const indicatorValuesFromFactRows = (facts: FactRow[]): IndicatorValueProjection[] =>
  [...facts]
    .sort((a, b) => {
      const da = typeof a.display_order === 'number' ? a.display_order : 10_000
      const db = typeof b.display_order === 'number' ? b.display_order : 10_000
      return da - db
    })
    .slice(0, TOOL_RESULT_PREVIEW_LIMIT)
    .map((fact) => ({
      indicator: fact.label,
      value: typeof fact.numeric_value === 'number' ? fact.numeric_value : fact.display_value,
      ...(fact.currency ? { currency: fact.currency } : {}),
      group: fact.group ?? null,
      ...(fact.metadata ? { metadata: fact.metadata } : {}),
    }))

export const sourceRowsFromRuntimeProvenance = (
  provenance: ProvenanceRecord[] | null | undefined
): SourceRow[] => {
  if (!Array.isArray(provenance) || provenance.length === 0) {
    return []
  }

  const seen = new Set<string>()
  const rows: SourceRow[] = []

  for (const record of provenance) {
    const url = runtimeSourceUrlFromProvenance(record)
    if (!url || seen.has(url)) {
      continue
    }
    seen.add(url)
    rows.push({
      url,
      title: record.title,
      source_type: record.source_kind,
    })
  }

  return rows
}

const withRuntimeSourceMetadata = (
  metadata: Record<string, unknown>,
  sources: SourceRow[]
): Record<string, unknown> => {
  if (sources.length === 0) {
    return metadata
  }

  return {
    ...metadata,
    source_urls: sources.map((source) => source.url),
    sources: sources.map((source) => source.title ?? source.url),
    source_urls_total: sources.length,
  }
}

export const metadataForRuntimeToolResult = (event: ToolResultEvent): Record<string, unknown> => {
  const evidence = Array.isArray(event.evidence) ? event.evidence : []
  const provenance = Array.isArray(event.provenance) ? event.provenance : []
  const display = normalizeToolDisplay(event.display)
  const output = isPlainRecord(event.output) ? event.output : null
  const rememberSummary = rememberToolSavedSummary(event.tool_name, output)
  const meta: Record<string, unknown> = {
    tool: event.tool_name,
    call_id: event.call_id,
    duration_ms: event.duration_ms,
    evidence_count: evidence.length,
    status: event.status,
  }
  if (event.item_id != null) meta.item_id = event.item_id
  if (event.output_index != null) meta.output_index = event.output_index
  if (event.provider_turn != null) meta.provider_turn = event.provider_turn

  if (isNonEmptyString(event.summary)) {
    meta.summary = event.summary.trim()
  }
  if (rememberSummary) {
    meta.summary = rememberSummary
  }

  const indicators = indicatorValuesFromFactRows(
    factRowsFromRuntimeRecords(evidence, provenance, {
      toolName: event.tool_name,
      toolOutput: event.output,
    })
  )
  if (indicators.length > 0) {
    meta.indicator_values = indicators
  }
  if (display) {
    meta.display = rememberSummary ? { ...display, label: rememberSummary } : display
  }

  if (event.tool_name === 'bookkeeping_suggest_defaults' && output) {
    if (typeof output.confidence === 'string' && output.confidence.trim()) {
      meta.bookkeeping_confidence = output.confidence.trim()
    }
    if (typeof output.match_count === 'number') {
      meta.bookkeeping_match_count = output.match_count
    }
    if (typeof output.overall_score === 'number') {
      meta.bookkeeping_overall_score = output.overall_score
    }
    if (typeof output.top_account_score === 'number') {
      meta.bookkeeping_top_account_score = output.top_account_score
    }
    if (typeof output.top_category_score === 'number') {
      meta.bookkeeping_top_category_score = output.top_category_score
    }
    if (typeof output.top_account_confidence === 'string' && output.top_account_confidence.trim()) {
      meta.bookkeeping_account_confidence = output.top_account_confidence.trim()
    }
    if (
      typeof output.top_category_confidence === 'string' &&
      output.top_category_confidence.trim()
    ) {
      meta.bookkeeping_category_confidence = output.top_category_confidence.trim()
    }
    if (typeof output.match_strategy === 'string' && output.match_strategy.trim()) {
      meta.bookkeeping_match_strategy = output.match_strategy.trim()
    }
    if (typeof output.candidate_source === 'string' && output.candidate_source.trim()) {
      meta.bookkeeping_candidate_source = output.candidate_source.trim()
    }
    if (Array.isArray(output.matched_terms)) {
      meta.bookkeeping_matched_terms = output.matched_terms
    }
    if (Array.isArray(output.recent_matches)) {
      meta.bookkeeping_recent_matches = output.recent_matches
    }
    if (Array.isArray(output.top_accounts)) {
      meta.bookkeeping_top_accounts = output.top_accounts
    }
    if (Array.isArray(output.top_categories)) {
      meta.bookkeeping_top_categories = output.top_categories
    }
  }

  return withRuntimeSourceMetadata(meta, sourceRowsFromRuntimeProvenance(provenance))
}

export const toolPermissionFromRuntimeRequest = (
  event: ToolPermissionRequestEvent
): ToolPermissionState => ({
  callId: event.call_id,
  toolName: event.tool_name,
  arguments: event.arguments ?? {},
  decision: 'ask',
  status: 'pending',
  reason: event.reason ?? null,
  matchedRule: event.matched_rule ?? null,
  ...(event.item_id != null ? { itemId: event.item_id } : {}),
  ...(event.output_index != null ? { outputIndex: event.output_index } : {}),
  ...(event.provider_turn != null ? { providerTurn: event.provider_turn } : {}),
})

export const toolPermissionFromRuntimeResolved = (
  event: ToolPermissionResolvedEvent
): ToolPermissionState => ({
  callId: event.call_id,
  toolName: event.tool_name,
  arguments: {},
  decision: event.decision,
  status:
    event.decision === 'ask'
      ? 'pending'
      : event.decision === 'deny'
        ? 'denied'
        : event.decision === 'passthrough'
          ? 'passthrough'
          : 'allowed',
  reason: event.reason ?? null,
  matchedRule: event.matched_rule ?? null,
  ...(event.item_id != null ? { itemId: event.item_id } : {}),
  ...(event.output_index != null ? { outputIndex: event.output_index } : {}),
  ...(event.provider_turn != null ? { providerTurn: event.provider_turn } : {}),
})

const metadataForToolPermissionRequest = (
  event: ToolPermissionRequestEvent
): Record<string, unknown> => {
  const display = normalizeToolDisplay(event.display)
  return {
    tool: event.tool_name,
    call_id: event.call_id,
    arguments: event.arguments,
    permission_status: 'pending',
    ...(event.item_id != null ? { item_id: event.item_id } : {}),
    ...(event.output_index != null ? { output_index: event.output_index } : {}),
    ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
    ...(isNonEmptyString(event.reason) ? { reason: event.reason.trim() } : {}),
    ...(isNonEmptyString(event.matched_rule) ? { matched_rule: event.matched_rule.trim() } : {}),
    ...(display ? { display } : {}),
  }
}

const askUserQuestionRequestMetadata = (
  event: ToolPermissionRequestEvent
): Record<string, unknown> => {
  const metadata = metadataForToolPermissionRequest(event)
  const { display: Display, ...rest } = metadata
  return rest
}

const metadataForToolPermissionResolved = (
  event: ToolPermissionResolvedEvent
): Record<string, unknown> => {
  const display = normalizeToolDisplay(event.display)
  return {
    tool: event.tool_name,
    call_id: event.call_id,
    permission_decision: event.decision,
    ...(event.item_id != null ? { item_id: event.item_id } : {}),
    ...(event.output_index != null ? { output_index: event.output_index } : {}),
    ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
    permission_status:
      event.decision === 'ask'
        ? 'pending'
        : event.decision === 'deny'
          ? 'denied'
          : event.decision === 'passthrough'
            ? 'passthrough'
            : 'allowed',
    ...(isNonEmptyString(event.reason) ? { reason: event.reason.trim() } : {}),
    ...(isNonEmptyString(event.matched_rule) ? { matched_rule: event.matched_rule.trim() } : {}),
    ...(display ? { display } : {}),
  }
}

const metadataForRunCompleted = (event: RunCompletedEvent): Record<string, unknown> => {
  const evidence = event.output.evidence
  const meta: Record<string, unknown> = {}

  if (event.output.duration_ms != null) {
    meta.duration_ms = event.output.duration_ms
  }
  if (event.output.usage) {
    meta.usage = event.output.usage
  }
  if (event.output.provider_model) {
    meta.provider_model = event.output.provider_model
  }
  if (Array.isArray(evidence?.records) && evidence.records.length > 0) {
    meta.evidence_count = evidence.records.length
  }

  return withRuntimeSourceMetadata(meta, sourceRowsFromRuntimeProvenance(evidence?.provenance))
}

type RuntimeThinkingContext = {
  timestamp?: number
  elapsedMs?: number
}

const buildRuntimeLog = (
  action: string,
  agent: LogChunk['agent'],
  context: RuntimeThinkingContext,
  metadata?: Record<string, unknown>
): ThinkingTimelineEvent => ({
  type: 'log',
  agent,
  action,
  timestamp: context.timestamp,
  elapsed_ms: context.elapsedMs,
  ...(metadata && Object.keys(metadata).length > 0 ? { metadata } : {}),
})

export const runtimeEventToThinkingTimeline = (
  event: RuntimeStreamEvent,
  context: RuntimeThinkingContext = {}
): ThinkingTimelineEvent[] => {
  switch (event.event) {
    case 'run_started':
      return [
        buildRuntimeLog('Starting analysis pipeline', 'orchestrator', context, {
          graph: event.graph,
          thread_id: event.thread_id,
          ...(event.metadata && Object.keys(event.metadata).length > 0
            ? { metadata: event.metadata }
            : {}),
        }),
      ]

    case 'phase': {
      const phaseLabel = humanizeRuntimeLabel(event.phase)
      const baseAction =
        event.status === 'started'
          ? `Starting ${phaseLabel}`
          : event.status === 'failed'
            ? `Failed ${phaseLabel}`
            : `Completed ${phaseLabel}`

      return [
        buildRuntimeLog(baseAction, 'orchestrator', context, {
          phase: event.phase,
          status: event.status,
          ...(isNonEmptyString(event.message) ? { summary: event.message.trim() } : {}),
          ...(event.metadata && Object.keys(event.metadata).length > 0
            ? { metadata: event.metadata }
            : {}),
        }),
      ]
    }

    case 'retrieval': {
      // Skill discovery (Layer 3) surfaces as a "Matched N skills" step — the
      // classifier's recommendations, not actual loads. Real loads render as
      // separate `Skill` tool rows ("Learned ..."). RAG prefetch stays
      // suppressed (noisy; context is still injected silently).
      if (event.source === 'skill') {
        const skillIds = (Array.isArray(event.items) ? event.items : [])
          .map((item) => item.provenance?.title)
          .filter((title): title is string => typeof title === 'string')
          .filter((skillId) => !isUserHiddenSkillId(skillId))
        const count = skillIds.length
        if (count <= 0) {
          return []
        }
        return [
          buildRuntimeLog(
            `Matched ${count} ${count === 1 ? 'skill' : 'skills'}`,
            'orchestrator',
            context,
            {
              source: 'skill',
              skills: skillIds,
            }
          ),
        ]
      }
      return []
    }

    case 'tool_call': {
      const display = normalizeToolDisplay(event.display)
      return [
        buildRuntimeLog(display?.label ?? `Calling ${event.tool_name}`, 'orchestrator', context, {
          tool: event.tool_name,
          call_id: event.call_id,
          arguments: event.arguments,
          ...(event.item_id != null ? { item_id: event.item_id } : {}),
          ...(event.output_index != null ? { output_index: event.output_index } : {}),
          ...(event.provider_turn != null ? { provider_turn: event.provider_turn } : {}),
          ...(display ? { display } : {}),
        }),
      ]
    }

    case 'tool_permission_request':
      if (event.tool_name === 'ask_user_question') {
        return [
          buildRuntimeLog(
            'Asking question',
            'orchestrator',
            context,
            askUserQuestionRequestMetadata(event)
          ),
        ]
      }
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(event.display, `Permission required for ${event.tool_name}`),
          'orchestrator',
          context,
          metadataForToolPermissionRequest(event)
        ),
      ]

    case 'tool_permission_resolved':
      if (event.tool_name === 'ask_user_question') {
        return []
      }
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(
            event.display,
            event.decision === 'ask'
              ? `Permission required for ${event.tool_name}`
              : event.decision === 'deny'
                ? `Permission denied for ${event.tool_name}`
                : event.decision === 'passthrough'
                  ? `Permission bypassed for ${event.tool_name}`
                  : `Permission allowed for ${event.tool_name}`
          ),
          'orchestrator',
          context,
          metadataForToolPermissionResolved(event)
        ),
      ]

    case 'tool_result':
      return [
        buildRuntimeLog(
          runtimeDisplayLabel(
            event.display,
            event.status === 'error' ? `Failed ${event.tool_name}` : `Completed ${event.tool_name}`
          ),
          'orchestrator',
          context,
          metadataForRuntimeToolResult(event)
        ),
      ]

    case 'verification':
      return [
        buildRuntimeLog(
          event.status === 'passed' ? 'Verification passed' : 'Verification flagged',
          'guardian',
          context,
          withRuntimeSourceMetadata(
            {
              verifier: event.verifier,
              status: event.status,
              summary: event.summary,
              issue_count: Array.isArray(event.issues) ? event.issues.length : 0,
              evidence_count: Array.isArray(event.evidence) ? event.evidence.length : 0,
            },
            sourceRowsFromRuntimeProvenance(event.provenance)
          )
        ),
      ]

    case 'artifact':
      return [
        buildRuntimeLog(
          `Generated ${event.artifact.title ?? humanizeRuntimeLabel(event.artifact.kind)} artifact`,
          'strategist',
          context,
          withRuntimeSourceMetadata(
            {
              artifact_id: event.artifact.artifact_id,
              kind: event.artifact.kind,
              mime_type: event.artifact.mime_type,
            },
            sourceRowsFromRuntimeProvenance(event.provenance)
          )
        ),
      ]

    case 'run_completed':
      return [
        buildRuntimeLog('Response ready', 'strategist', context, metadataForRunCompleted(event)),
      ]

    case 'run_failed':
      return [
        buildRuntimeLog('Runtime failed', 'strategist', context, {
          code: event.error.code,
          message: event.error.message,
          retryable: event.error.retryable,
        }),
      ]

    case 'reasoning_delta':
      return []

    case 'reasoning':
      return []

    case 'assistant_message_started':
      return []

    case 'assistant_message_delta':
      return []

    case 'assistant_message':
      return []

    case 'answer_delta':
      return []
  }

  return []
}

/**
 * Maps a wire `reasoning_delta` SSE event to the internal `ReasoningDeltaEvent` timeline shape.
 * Kept only for compatibility with older direct tests/helpers; visible timeline projection drops
 * reasoning deltas so provider reasoning text is not shown or replayed in the chat UI.
 */
export const reasoningDeltaToTimelineEvent = (
  event: ReasoningDeltaEvent,
  context: { timestamp?: number; elapsedMs?: number } = {}
): InternalReasoningDeltaEvent => {
  const wire = (event as { elapsed_ms?: number | null }).elapsed_ms
  const fromServer =
    typeof wire === 'number' && Number.isFinite(wire) && wire >= 0 ? wire : undefined
  return {
    type: 'reasoning_delta',
    text: event.delta,
    timestamp: context.timestamp ?? 0,
    elapsed_ms: fromServer !== undefined ? fromServer : (context.elapsedMs ?? 0),
  }
}

/**
 * Returns the reasoning token count from a wire `reasoning` event, or 0 if absent/undefined.
 * UI projection intentionally does not turn this into visible thinking text.
 */
export const reasoningTokensFromEvent = (event: ReasoningEvent): number =>
  event.reasoning_tokens ?? 0

export const normalizeThinkingTimeline = (value: unknown): ThinkingTimelineEvent[] => {
  if (!Array.isArray(value)) {
    return []
  }

  return value.flatMap((entry): ThinkingTimelineEvent[] => {
    if (!entry || typeof entry !== 'object') {
      return []
    }

    const raw = entry as Record<string, unknown>
    const ts = typeof raw.timestamp === 'number' ? raw.timestamp : undefined
    const elapsedMs = typeof raw.elapsed_ms === 'number' ? raw.elapsed_ms : undefined

    if (raw.type === 'log') {
      return [raw as unknown as ThinkingTimelineEvent]
    }

    if (raw.type === 'reasoning_delta' && typeof raw.text === 'string') {
      return []
    }

    if (typeof raw.event === 'string') {
      return runtimeEventToThinkingTimeline(raw as RuntimeStreamEvent, {
        timestamp: ts,
        elapsedMs,
      })
    }

    if (raw.type === 'thinking' && typeof raw.reasoning_tokens === 'number') {
      return []
    }

    if (raw.type === 'tool_start' && typeof raw.tool_name === 'string') {
      return [
        {
          type: 'log' as const,
          agent: 'orchestrator' as const,
          action: `Calling ${raw.tool_name}`,
          timestamp: ts,
          metadata: { tool: raw.tool_name, call_id: raw.call_id },
        },
      ]
    }

    if (raw.type === 'tool_end' && typeof raw.tool_name === 'string') {
      return [
        {
          type: 'log' as const,
          agent: 'orchestrator' as const,
          action: `Completed ${raw.tool_name}`,
          timestamp: ts,
          metadata: metadataForToolEnd(raw),
        },
      ]
    }

    if (raw.type === 'source' && typeof raw.url === 'string') {
      return [
        {
          type: 'log' as const,
          agent: 'scout' as const,
          action: `Found source: ${typeof raw.title === 'string' ? raw.title : raw.url}`,
          timestamp: ts,
          metadata: { source_urls: [raw.url], sources: [raw.url] },
        },
      ]
    }

    return []
  })
}

function proposalGroupPayloadToView(g: ProposalGroupPayload): ProposalGroupView {
  return {
    group_id: g.group_id,
    kind: g.kind,
    status: g.status,
    title: g.title,
    summary: g.summary,
    version: g.version,
    created_at: g.created_at,
    approved_at: g.approved_at ?? null,
    executed_at: g.executed_at ?? null,
    expires_at: g.expires_at ?? null,
    items: g.items.map((it) => ({
      item_id: it.item_id,
      display_order: it.display_order,
      action_type: it.action_type,
      status: it.status,
      execution_result:
        it.execution_result && typeof it.execution_result === 'object' ? it.execution_result : null,
      legacy_proposal_id:
        typeof it.legacy_proposal_id === 'string' && it.legacy_proposal_id
          ? it.legacy_proposal_id
          : null,
      current_revision: {
        revision_id: it.current_revision.revision_id,
        supersedes_revision_id: it.current_revision.supersedes_revision_id ?? null,
        summary: it.current_revision.summary,
        details: { ...it.current_revision.details },
        impact_snapshot: { ...it.current_revision.impact_snapshot },
        payload: { ...it.current_revision.payload },
        status: it.current_revision.status,
        created_at: it.current_revision.created_at,
      },
    })),
  }
}

export function proposalGroupFromToolOutput(
  toolName: string,
  output: unknown
): ProposalGroupView | null {
  if (!toolName.startsWith('propose_')) {
    return null
  }
  const parsed = parseProposalGroupFromToolOutput(output)
  if (!parsed) {
    return null
  }
  return proposalGroupPayloadToView(parsed)
}

export function upsertProposalGroups(
  groups: ProposalGroupView[],
  next: ProposalGroupView
): ProposalGroupView[] {
  const idx = groups.findIndex((x) => x.group_id === next.group_id)
  if (idx === -1) {
    return [...groups, next]
  }
  const copy = [...groups]
  copy[idx] = next
  return copy
}

export function normalizeStoredProposalGroups(value: unknown): ProposalGroupView[] {
  if (!Array.isArray(value)) {
    return []
  }
  return value.flatMap((entry) => {
    const parsed = parseProposalGroupPayload(entry)
    if (parsed) {
      return [proposalGroupPayloadToView(parsed)]
    }
    const g = proposalGroupFromToolOutput('propose_transaction', {
      proposal_group: entry,
      summary: '',
    })
    return g ? [g] : []
  })
}

export const normalizeStoredToolPermissions = (value: unknown): ToolPermissionState[] => {
  if (!Array.isArray(value)) {
    return []
  }

  return value.flatMap((entry) => {
    if (!entry || typeof entry !== 'object') {
      return []
    }

    const candidate = entry as Record<string, unknown>
    const callId =
      typeof candidate.call_id === 'string'
        ? candidate.call_id
        : typeof candidate.callId === 'string'
          ? candidate.callId
          : null
    const toolName =
      typeof candidate.tool_name === 'string'
        ? candidate.tool_name
        : typeof candidate.toolName === 'string'
          ? candidate.toolName
          : null
    const decision =
      candidate.decision === 'ask' ||
      candidate.decision === 'allow' ||
      candidate.decision === 'deny' ||
      candidate.decision === 'passthrough'
        ? candidate.decision
        : null

    if (!callId || !toolName || !decision) {
      return []
    }

    const rawArguments = candidate.arguments
    const argumentsValue =
      rawArguments && typeof rawArguments === 'object' && !Array.isArray(rawArguments)
        ? (rawArguments as Record<string, unknown>)
        : {}
    const status =
      candidate.status === 'pending' ||
      candidate.status === 'allowed' ||
      candidate.status === 'denied' ||
      candidate.status === 'passthrough'
        ? candidate.status
        : decision === 'ask'
          ? 'pending'
          : decision === 'deny'
            ? 'denied'
            : decision === 'passthrough'
              ? 'passthrough'
              : 'allowed'

    return [
      {
        callId,
        toolName,
        arguments: argumentsValue,
        decision,
        status,
        reason: typeof candidate.reason === 'string' ? candidate.reason : null,
        matchedRule:
          typeof candidate.matched_rule === 'string'
            ? candidate.matched_rule
            : typeof candidate.matchedRule === 'string'
              ? candidate.matchedRule
              : null,
      },
    ]
  })
}

/**
 * Creates a throttled function that BATCHES all calls during the interval.
 * Unlike a normal throttle that only keeps the last call, this accumulates
 * all items and flushes them together - critical for streaming data.
 */
export function createBatchedThrottle<T>(
  fn: (items: T[]) => void,
  interval: number
): { add: (item: T) => void; flush: () => void } {
  let batch: T[] = []
  let timeoutId: ReturnType<typeof setTimeout> | null = null
  let lastExecution = 0

  const flushBatch = () => {
    if (batch.length > 0) {
      fn(batch)
      batch = []
      lastExecution = Date.now()
    }
    if (timeoutId) {
      clearTimeout(timeoutId)
      timeoutId = null
    }
  }

  const add = (item: T) => {
    batch.push(item)

    const now = Date.now()
    const timeSinceLastExecution = now - lastExecution

    if (timeSinceLastExecution >= interval) {
      flushBatch()
    } else if (!timeoutId) {
      timeoutId = setTimeout(flushBatch, interval - timeSinceLastExecution)
    }
  }

  return { add, flush: flushBatch }
}

export const EMPTY_PARTS: AnalysisPart[] = []
const INLINE_TOKEN_RE = /[\{｛]{2}\s*(FACT|ARTIFACT|PROPOSAL)\s*[:：]\s*([^}｝]+?)\s*[\}｝]{2}/gi
const LEGACY_TRANSIENT_ANSWER_TEXTS = new Set([
  'Please review and approve the pending request before we continue.',
  'Please review the proposal below, edit fields there if needed, and approve or reject using those controls.',
])

const isLegacyTransientAnswerText = (value: string | null | undefined): boolean =>
  typeof value === 'string' && LEGACY_TRANSIENT_ANSWER_TEXTS.has(value.trim())

export const analysisPartsFromMarkdown = (markdown: string | null | undefined): AnalysisPart[] => {
  if (!isNonEmptyString(markdown)) {
    return [...EMPTY_PARTS]
  }

  const parts: AnalysisPart[] = []
  let lastIndex = 0

  for (const match of markdown.matchAll(INLINE_TOKEN_RE)) {
    const tokenType = match[1]?.trim()
    const tokenId = match[2]?.trim()
    const tokenIndex = match.index ?? 0

    if (tokenIndex > lastIndex) {
      parts.push({ type: 'text', text: markdown.slice(lastIndex, tokenIndex) })
    }

    if (tokenType?.toUpperCase() === 'FACT' && tokenId) {
      parts.push({ type: 'ref', fact_id: tokenId })
    } else if (tokenType?.toUpperCase() === 'ARTIFACT' && tokenId) {
      parts.push({ type: 'artifact_ref', artifact_id: tokenId })
    } else if (tokenType?.toUpperCase() === 'PROPOSAL' && tokenId) {
      parts.push({ type: 'proposal_ref', group_id: tokenId })
    } else {
      parts.push({ type: 'text', text: match[0] })
    }

    lastIndex = tokenIndex + match[0].length
  }

  if (lastIndex < markdown.length) {
    parts.push({ type: 'text', text: markdown.slice(lastIndex) })
  }

  return parts.length > 0 ? parts : [{ type: 'text', text: markdown }]
}

const cloneAnalysisPart = (part: AnalysisPart): AnalysisPart =>
  part.type === 'text'
    ? { type: 'text', text: part.text }
    : part.type === 'ref'
      ? { type: 'ref', fact_id: part.fact_id }
      : part.type === 'artifact_ref'
        ? { type: 'artifact_ref', artifact_id: part.artifact_id }
        : { type: 'proposal_ref', group_id: part.group_id }

const formatSessionTimestamp = (createdAt: string): string =>
  new Date(createdAt).toLocaleTimeString('en-US', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })

const failedHistoryContent = (item: SessionHistoryItem): string => {
  const markdown = isNonEmptyString(item.markdown) ? item.markdown.trim() : null
  if (markdown?.startsWith('## Run failed')) {
    const detail = markdown.replace(/^## Run failed\s*/, '').trim()
    return detail ? `Error: ${detail}` : 'Error: Analysis failed.'
  }

  const summary = isNonEmptyString(item.response_summary) ? item.response_summary.trim() : null
  if (summary) {
    return summary.startsWith('Error:') ? summary : `Error: ${summary}`
  }

  return 'Error: Analysis failed.'
}

/** True when this history row is a tool-permission continuation (persisted or legacy shape). */
export const isToolPermissionHistoryRow = (item: SessionHistoryItem): boolean => {
  if (item.interaction_kind === 'tool_permission_decision') {
    return true
  }
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return false
  }
  const callId = metadata.call_id
  const toolName = metadata.tool_name
  if (
    typeof callId !== 'string' ||
    !callId.trim() ||
    typeof toolName !== 'string' ||
    !toolName.trim()
  ) {
    return false
  }
  const decision = metadata.decision
  const approved = metadata.approved
  return decision === 'allow' || decision === 'deny' || approved === true || approved === false
}

const toolPermissionHistoryContent = (item: SessionHistoryItem): string | null => {
  if (!isToolPermissionHistoryRow(item)) {
    return null
  }

  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return null
  }

  const toolName =
    typeof metadata.tool_name === 'string' && metadata.tool_name.trim().length > 0
      ? metadata.tool_name.trim()
      : null
  const decision =
    metadata.decision === 'allow' || metadata.decision === 'deny'
      ? metadata.decision
      : metadata.approved === true
        ? 'allow'
        : metadata.approved === false
          ? 'deny'
          : null

  if (!toolName || !decision) {
    return null
  }

  const action = decision === 'allow' ? 'Approved' : 'Denied'
  return `${action} tool permission for ${toolName}.`
}

const historyUserContent = (item: SessionHistoryItem): string =>
  toolPermissionHistoryContent(item) ?? item.query

const historyMentions = (item: SessionHistoryItem): ChatMention[] | undefined => {
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return undefined
  const rawMentions = metadata.mentions
  if (!Array.isArray(rawMentions)) return undefined
  const mentions = rawMentions.flatMap((raw): ChatMention[] => {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return []
    const candidate = raw as Record<string, unknown>
    if (candidate.type !== 'account') return []
    if (typeof candidate.id !== 'string' || typeof candidate.label_snapshot !== 'string') return []
    return [
      {
        type: 'account',
        id: candidate.id,
        label_snapshot: candidate.label_snapshot,
        account_type: typeof candidate.account_type === 'string' ? candidate.account_type : null,
        subtype: typeof candidate.subtype === 'string' ? candidate.subtype : null,
        currency_code: typeof candidate.currency_code === 'string' ? candidate.currency_code : null,
        card_network: typeof candidate.card_network === 'string' ? candidate.card_network : null,
        card_last4: typeof candidate.card_last4 === 'string' ? candidate.card_last4 : null,
      },
    ]
  })
  return mentions.length > 0 ? mentions : undefined
}

const historyToolPermissionMetadata = (
  item: SessionHistoryItem
): { callId: string; toolName: string } | null => {
  const metadata = item.interaction_metadata
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) {
    return null
  }
  const callId =
    typeof metadata.call_id === 'string' && metadata.call_id.trim().length > 0
      ? metadata.call_id.trim()
      : null
  const toolName =
    typeof metadata.tool_name === 'string' && metadata.tool_name.trim().length > 0
      ? metadata.tool_name.trim()
      : null
  if (!callId || !toolName) {
    return null
  }
  return { callId, toolName }
}

const isAskUserQuestionDecisionHistoryRow = (item: SessionHistoryItem): boolean => {
  if (!isToolPermissionHistoryRow(item)) {
    return false
  }
  return historyToolPermissionMetadata(item)?.toolName === 'ask_user_question'
}

const mergeAskUserQuestionDecisionIntoPreviousMessage = (
  messages: ChatMessage[],
  options: {
    callId: string
    strategistMessage: ChatMessage
    toolPermissions: ToolPermissionState[]
  }
): boolean => {
  const { callId, strategistMessage, toolPermissions } = options
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const candidate = messages[index]
    if (candidate.role !== 'strategist' || !candidate.toolPermissions?.length) {
      continue
    }
    if (!candidate.toolPermissions.some((permission) => permission.callId === callId)) {
      continue
    }

    const nextFacts = (strategistMessage.facts ?? []).reduce(
      (facts, fact) => upsertFactRows(facts, fact),
      candidate.facts ?? []
    )
    const nextSources = (strategistMessage.sources ?? []).reduce(
      (sources, source) => upsertSourceRows(sources, source),
      candidate.sources ?? []
    )
    const nextProposalGroups = (strategistMessage.proposalGroups ?? []).reduce(
      (groups, group) => upsertProposalGroups(groups, group),
      candidate.proposalGroups ?? []
    )
    const nextArtifacts = [
      ...(candidate.artifacts ?? []),
      ...(strategistMessage.artifacts ?? []).filter(
        (artifact) =>
          !(candidate.artifacts ?? []).some(
            (existing) => existing.artifact_id === artifact.artifact_id
          )
      ),
    ]
    const nextVerifiedClaimsByFactId = new Map(
      (candidate.verifiedClaims ?? []).map((claim) => [claim.fact_id, claim] as const)
    )
    for (const claim of strategistMessage.verifiedClaims ?? []) {
      nextVerifiedClaimsByFactId.set(claim.fact_id, claim)
    }
    const nextParts = hasAnalysisParts(strategistMessage.parts)
      ? strategistMessage.parts
      : candidate.parts

    Object.assign(candidate, {
      content:
        deriveMarkdownFromParts(nextParts, nextFacts) ||
        candidate.content ||
        strategistMessage.content,
      interactionId: strategistMessage.interactionId,
      sourceUrls: deriveSourceUrlsFromFacts(
        nextFacts,
        [...(candidate.sourceUrls ?? []), ...(strategistMessage.sourceUrls ?? [])],
        nextSources
      ),
      sources: nextSources,
      artifacts: nextArtifacts,
      proposalGroups: nextProposalGroups,
      usage: strategistMessage.usage ?? candidate.usage ?? null,
      durationMs: strategistMessage.durationMs ?? candidate.durationMs ?? null,
      formulas: { ...(candidate.formulas ?? {}), ...(strategistMessage.formulas ?? {}) },
      parts: nextParts,
      facts: nextFacts,
      verifiedClaims: [...nextVerifiedClaimsByFactId.values()],
      formulaFactIds: {
        ...(candidate.formulaFactIds ?? {}),
        ...(strategistMessage.formulaFactIds ?? {}),
      },
      references: [...(candidate.references ?? []), ...(strategistMessage.references ?? [])],
      thinkingSteps: appendThinkingSteps(
        candidate.thinkingSteps,
        strategistMessage.thinkingSteps,
        MAX_THINKING_STEPS
      ),
      runTimeline: mergeRunTimelineItems(candidate.runTimeline, strategistMessage.runTimeline),
      thinkingStartTime: candidate.thinkingStartTime ?? strategistMessage.thinkingStartTime,
      timestamp: strategistMessage.timestamp,
      ref: strategistMessage.ref,
    })

    for (const permission of toolPermissions) {
      candidate.toolPermissions = upsertToolPermissions(candidate.toolPermissions, permission)
      if (permission.toolName === 'ask_user_question') {
        candidate.runTimeline = mergeRunTimelineItems(candidate.runTimeline, [
          { kind: 'ask_question', callId: permission.callId, permission },
        ])
      }
    }
    return true
  }

  return false
}

export const normalizeStoredAnalysisParts = (value: unknown): AnalysisPart[] => {
  if (!Array.isArray(value)) {
    return [...EMPTY_PARTS]
  }

  const normalized: AnalysisPart[] = []

  for (const part of value) {
    if (!part || typeof part !== 'object') {
      continue
    }

    if (
      (part as { type?: unknown }).type === 'text' &&
      typeof (part as { text?: unknown }).text === 'string'
    ) {
      const text = (part as { text: string }).text
      const recovered = analysisPartsFromMarkdown(text)
      normalized.push(...(recovered.length > 0 ? recovered : [{ type: 'text', text } as const]))
      continue
    }

    if (
      (part as { type?: unknown }).type === 'ref' &&
      typeof (part as { fact_id?: unknown }).fact_id === 'string' &&
      (part as { fact_id: string }).fact_id.length > 0
    ) {
      normalized.push({
        type: 'ref',
        fact_id: (part as { fact_id: string }).fact_id,
      })
      continue
    }

    if (
      (part as { type?: unknown }).type === 'artifact_ref' &&
      typeof (part as { artifact_id?: unknown }).artifact_id === 'string' &&
      (part as { artifact_id: string }).artifact_id.length > 0
    ) {
      normalized.push({
        type: 'artifact_ref',
        artifact_id: (part as { artifact_id: string }).artifact_id,
      })
      continue
    }

    if (
      (part as { type?: unknown }).type === 'proposal_ref' &&
      typeof (part as { group_id?: unknown }).group_id === 'string' &&
      (part as { group_id: string }).group_id.length > 0
    ) {
      normalized.push({
        type: 'proposal_ref',
        group_id: (part as { group_id: string }).group_id,
      })
    }
  }

  return normalized
}

const stripLegacyTransientParts = (parts: AnalysisPart[]): AnalysisPart[] => {
  if (
    parts.length === 1 &&
    parts[0]?.type === 'text' &&
    isLegacyTransientAnswerText(parts[0].text)
  ) {
    return [...EMPTY_PARTS]
  }
  return parts
}

export const normalizeStoredVerifiedClaims = (value: unknown): VerifiedClaim[] => {
  if (!Array.isArray(value)) {
    return []
  }

  const normalized: VerifiedClaim[] = []
  for (const claim of value) {
    if (!claim || typeof claim !== 'object') {
      continue
    }

    const candidate = claim as Partial<VerifiedClaim>
    if (
      typeof candidate.fact_id === 'string' &&
      candidate.fact_id.length > 0 &&
      typeof candidate.label === 'string' &&
      typeof candidate.source === 'string' &&
      typeof candidate.display_value === 'string' &&
      typeof candidate.match_type === 'string' &&
      typeof candidate.confidence === 'number' &&
      typeof candidate.tooltip === 'string'
    ) {
      normalized.push({
        fact_id: candidate.fact_id,
        label: candidate.label,
        source: candidate.source as VerifiedClaim['source'],
        display_value: candidate.display_value,
        numeric_value: typeof candidate.numeric_value === 'number' ? candidate.numeric_value : null,
        unit: typeof candidate.unit === 'string' ? candidate.unit : null,
        match_type: candidate.match_type as VerifiedClaim['match_type'],
        confidence: candidate.confidence,
        tooltip: candidate.tooltip,
      })
    }
  }

  return normalized
}

export const hasAnalysisParts = (
  parts: AnalysisPart[] | null | undefined
): parts is AnalysisPart[] => Array.isArray(parts) && parts.length > 0

export const ensureAnalysisParts = (parts: AnalysisPart[] | null | undefined): AnalysisPart[] =>
  normalizeStoredAnalysisParts(parts).map(cloneAnalysisPart)

export const appendThinkingSteps = (
  existing: ThinkingTimelineEvent[] | null | undefined,
  next: ThinkingTimelineEvent[] | null | undefined,
  limit = MAX_THINKING_STEPS
): ThinkingTimelineEvent[] => {
  if (limit <= 0) {
    return []
  }

  const combined = coalesceAdjacentReasoningDeltas([...(existing ?? []), ...(next ?? [])])
  if (combined.length <= limit) {
    return combined
  }

  if (limit === 1) {
    return [combined[combined.length - 1]]
  }

  return [combined[0], ...combined.slice(-(limit - 1))]
}

const runTimelineItemKey = (item: RunTimelineItem): string => {
  switch (item.kind) {
    case 'tool':
    case 'ask_question':
    case 'permission':
      return `${item.kind}:${item.callId}`
    case 'proposal':
      return `proposal:${item.groupId}`
    default:
      return `${item.kind}:${item.itemId}`
  }
}

const mergeToolRunTimelineItem = (
  previous: Extract<RunTimelineItem, { kind: 'tool' }>,
  next: Extract<RunTimelineItem, { kind: 'tool' }>
): Extract<RunTimelineItem, { kind: 'tool' }> => {
  const previousMetadata = isPlainRecord(previous.step.metadata) ? previous.step.metadata : {}
  const nextMetadata = isPlainRecord(next.step.metadata) ? next.step.metadata : {}
  const previousDisplay = previous.display ?? normalizeToolDisplay(previousMetadata.display)
  const nextDisplay = next.display ?? normalizeToolDisplay(nextMetadata.display)
  const resultStatus =
    nextMetadata.status === 'success' || nextMetadata.status === 'error'
      ? nextMetadata.status
      : null
  const resultSummary = isNonEmptyString(nextMetadata.summary) ? nextMetadata.summary.trim() : null
  const mergedDisplayInput =
    previousDisplay || nextDisplay
      ? {
          ...(previousDisplay ?? {}),
          ...(nextDisplay ?? {}),
          ...(nextDisplay?.state ? {} : resultStatus ? { state: resultStatus } : {}),
          ...(nextDisplay?.label ? {} : resultSummary ? { label: resultSummary } : {}),
        }
      : null
  const mergedDisplay = normalizeToolDisplay(mergedDisplayInput)

  return {
    ...previous,
    ...next,
    display: mergedDisplay,
    step: {
      ...previous.step,
      ...next.step,
      metadata: {
        ...previousMetadata,
        ...nextMetadata,
        ...(mergedDisplay ? { display: mergedDisplay } : {}),
      },
    },
  }
}

/** Merge new run items without moving the position established by each item's first event. */
export const mergeRunTimelineItems = (
  existing: RunTimelineItem[] | null | undefined,
  next: RunTimelineItem[] | null | undefined
): RunTimelineItem[] => {
  let merged = [...(existing ?? [])]
  for (const nextItem of next ?? []) {
    const key = runTimelineItemKey(nextItem)
    const index = merged.findIndex((item) => runTimelineItemKey(item) === key)
    if (index < 0) {
      merged = [...merged, nextItem]
      continue
    }
    const previousItem = merged[index]
    let replacement = nextItem
    if (previousItem.kind === 'tool' && nextItem.kind === 'tool') {
      replacement = mergeToolRunTimelineItem(previousItem, nextItem)
    } else if (
      (previousItem.kind === 'permission' || previousItem.kind === 'ask_question') &&
      previousItem.kind === nextItem.kind
    ) {
      const permission = upsertToolPermissions([previousItem.permission], nextItem.permission)[0]
      replacement = permission ? { ...previousItem, ...nextItem, permission } : nextItem
    }
    merged = merged.map((item, itemIndex) => (itemIndex === index ? replacement : item))
  }
  return merged
}

/** Convert unfinished tool rows into a terminal error state on stop/failure. */
export const settleRunningRunTimelineTools = (
  items: RunTimelineItem[] | null | undefined,
  summary: string
): RunTimelineItem[] =>
  (items ?? []).map((item) => {
    if (item.kind !== 'tool') {
      return item
    }
    const metadata = isPlainRecord(item.step.metadata) ? item.step.metadata : {}
    const display = isPlainRecord(metadata.display) ? metadata.display : null
    const isTerminal =
      metadata.status === 'success' ||
      metadata.status === 'error' ||
      display?.state === 'success' ||
      display?.state === 'error'
    if (isTerminal) {
      return item
    }
    return {
      ...item,
      step: {
        ...item.step,
        action: `Failed ${item.toolName}: ${summary}`,
        metadata: {
          ...metadata,
          status: 'error',
          summary,
          ...(display
            ? {
                display: {
                  ...display,
                  state: 'error',
                  label: summary,
                },
              }
            : {}),
        },
      },
    }
  })

const isThinkingReasoningDelta = (
  event: ThinkingTimelineEvent
): event is Extract<ThinkingTimelineEvent, { type: 'reasoning_delta' }> =>
  event.type === 'reasoning_delta'

const coalesceAdjacentReasoningDeltas = (
  steps: ThinkingTimelineEvent[]
): ThinkingTimelineEvent[] => {
  const out: ThinkingTimelineEvent[] = []

  for (const step of steps) {
    const previous = out[out.length - 1]
    if (previous && isThinkingReasoningDelta(previous) && isThinkingReasoningDelta(step)) {
      out[out.length - 1] = {
        ...previous,
        text: `${previous.text}${step.text}`,
        timestamp: previous.timestamp || step.timestamp,
        elapsed_ms: Math.max(previous.elapsed_ms ?? 0, step.elapsed_ms ?? 0),
      }
      continue
    }
    out.push(step)
  }

  return out
}

export const upsertFactRows = (existing: FactRow[] | undefined, nextFact: FactRow): FactRow[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((fact) => fact.id === nextFact.id)

  if (nextIndex < 0) {
    return [...current, nextFact]
  }

  const previousFact = current[nextIndex]
  const mergedFact: FactRow = {
    ...previousFact,
    ...nextFact,
    source: previousFact.source,
    kind: previousFact.kind,
    fact_scope: previousFact.fact_scope,
    numeric_value: nextFact.numeric_value ?? previousFact.numeric_value,
    unit: nextFact.unit ?? previousFact.unit,
    currency: nextFact.currency ?? previousFact.currency,
    query_timestamp: nextFact.query_timestamp || previousFact.query_timestamp,
    tool_name: nextFact.tool_name ?? previousFact.tool_name,
    api_endpoint: nextFact.api_endpoint ?? previousFact.api_endpoint,
    field_path: nextFact.field_path ?? previousFact.field_path,
    raw_fields: nextFact.raw_fields ?? previousFact.raw_fields,
    url: nextFact.url ?? previousFact.url,
    calculation_method: nextFact.calculation_method ?? previousFact.calculation_method,
    confidence: nextFact.confidence ?? previousFact.confidence,
    group: nextFact.group ?? previousFact.group,
    metadata: nextFact.metadata ?? previousFact.metadata,
    display_order: nextFact.display_order ?? previousFact.display_order,
  }

  return current.map((fact, index) => (index === nextIndex ? mergedFact : fact))
}

export const upsertSourceRows = (
  existing: SourceRow[] | undefined,
  nextSource: SourceRow
): SourceRow[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((source) => source.url === nextSource.url)

  if (nextIndex < 0) {
    return [...current, nextSource]
  }

  return current.map((source, index) => (index === nextIndex ? nextSource : source))
}

export const upsertToolPermissions = (
  existing: ToolPermissionState[] | undefined,
  nextPermission: ToolPermissionState
): ToolPermissionState[] => {
  const current = existing ?? []
  const nextIndex = current.findIndex((permission) => permission.callId === nextPermission.callId)

  if (nextIndex < 0) {
    return [...current, nextPermission]
  }

  const previousPermission = current[nextIndex]
  const nextArguments = nextPermission.arguments ?? {}
  const keepTerminalDecision =
    previousPermission.status !== 'pending' && nextPermission.status === 'pending'
  const mergedPermission: ToolPermissionState = {
    ...previousPermission,
    ...nextPermission,
    arguments:
      Object.keys(nextArguments).length > 0
        ? { ...(previousPermission.arguments ?? {}), ...nextArguments }
        : previousPermission.arguments,
    decision: keepTerminalDecision ? previousPermission.decision : nextPermission.decision,
    status: keepTerminalDecision ? previousPermission.status : nextPermission.status,
    reason: keepTerminalDecision
      ? (previousPermission.reason ?? null)
      : (nextPermission.reason ?? previousPermission.reason ?? null),
    matchedRule: keepTerminalDecision
      ? (previousPermission.matchedRule ?? null)
      : (nextPermission.matchedRule ?? previousPermission.matchedRule ?? null),
  }

  return current.map((permission, index) => (index === nextIndex ? mergedPermission : permission))
}

/**
 * Resolve the timeline snapshot and the message-level permission snapshot without
 * allowing a late/replayed pending event to reopen an already terminal decision.
 * Both the transcript row and the composer dock must use this same resolver so
 * they cannot disagree about whether a question is still active.
 */
export const resolveTimelineToolPermission = (
  timelinePermission: ToolPermissionState,
  storedPermission: ToolPermissionState | undefined
): ToolPermissionState => {
  if (!storedPermission) return timelinePermission
  return upsertToolPermissions([timelinePermission], storedPermission)[0] ?? timelinePermission
}

export const appendAnalysisPart = (
  parts: AnalysisPart[] | null | undefined,
  part: AnalysisPart
): AnalysisPart[] => [...ensureAnalysisParts(parts), cloneAnalysisPart(part)]

export const deriveMarkdownFromParts = (
  parts: AnalysisPart[] | null | undefined,
  facts: FactRow[] | undefined
): string => {
  if (!parts?.length) {
    return ''
  }

  const factLookup = new Map((facts ?? []).map((fact) => [fact.id, fact.display_value]))
  return parts
    .map((part) => {
      if (part.type === 'text') {
        return part.text
      }
      if (part.type === 'artifact_ref' || part.type === 'proposal_ref') {
        return ''
      }
      return factLookup.get(part.fact_id) ?? `[${part.fact_id}]`
    })
    .join('')
}

export type LlmPricingTier = {
  inputPerMTok: number
  outputPerMTok: number
  /** When true, reasoning tokens bill at the output rate (Gemini). */
  billReasoningAsOutput?: boolean
}

/** Published on-demand rates (USD / MTok). Update when provider price cards change. */
export const LLM_PRICING_BY_MODEL: Record<string, LlmPricingTier> = {
  'gemini-3.5-flash': { inputPerMTok: 1.5, outputPerMTok: 9.0, billReasoningAsOutput: true },
  'gemini-3-flash-preview': { inputPerMTok: 0.5, outputPerMTok: 3.0, billReasoningAsOutput: true },
  'grok-4.5': { inputPerMTok: 2.0, outputPerMTok: 6.0 },
  'grok-4.5-latest': { inputPerMTok: 2.0, outputPerMTok: 6.0 },
  'grok-4.3-latest': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
  'grok-4.3': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
  'grok-4-1-fast-reasoning': { inputPerMTok: 1.25, outputPerMTok: 2.5 },
}

export const DEFAULT_LLM_PRICING_MODEL = 'grok-4.3-latest'

export const resolveLlmPricingTier = (modelId?: string | null): LlmPricingTier => {
  const normalized = modelId?.trim().toLowerCase() ?? ''
  if (normalized && LLM_PRICING_BY_MODEL[normalized]) {
    return LLM_PRICING_BY_MODEL[normalized]
  }
  for (const [key, tier] of Object.entries(LLM_PRICING_BY_MODEL)) {
    if (normalized.includes(key)) {
      return tier
    }
  }
  return LLM_PRICING_BY_MODEL[DEFAULT_LLM_PRICING_MODEL]
}

export const estimateLlmRunCostUsd = (
  usage: UsageSummary | null | undefined,
  modelId?: string | null
): number | null => {
  if (!usage) {
    return null
  }
  const inputTokens = usage.input_tokens ?? 0
  const outputTokens = usage.output_tokens ?? 0
  const reasoningTokens = usage.reasoning_tokens ?? 0
  if (inputTokens + outputTokens + reasoningTokens <= 0) {
    return null
  }

  const tier = resolveLlmPricingTier(modelId)
  const billableOutput = outputTokens + (tier.billReasoningAsOutput ? reasoningTokens : 0)
  const inputCost = (inputTokens / 1_000_000) * tier.inputPerMTok
  const outputCost = (billableOutput / 1_000_000) * tier.outputPerMTok
  return inputCost + outputCost
}

export const formatUsdEstimate = (amount: number | null | undefined): string | null => {
  if (amount == null || !Number.isFinite(amount) || amount <= 0) {
    return null
  }
  if (amount < 0.001) {
    return '< $0.001'
  }
  if (amount < 0.01) {
    return `~$${amount.toFixed(3)}`
  }
  if (amount < 1) {
    return `~$${amount.toFixed(2)}`
  }
  return `~$${amount.toFixed(2)}`
}

export const formatRunCostSummary = (
  usage: UsageSummary | null | undefined,
  modelId?: string | null
): string | null => formatUsdEstimate(estimateLlmRunCostUsd(usage, modelId))

export const formatReasoningTokenSummary = (
  usage: UsageSummary | null | undefined
): string | undefined => {
  const reasoningTokens = usage?.reasoning_tokens ?? 0
  if (reasoningTokens <= 0) {
    return undefined
  }
  return `Used ${reasoningTokens.toLocaleString()} reasoning tokens.`
}

/** Keep only browser-openable web URLs; drop blanks and internal locators. */
const dedupeHttpSourceUrls = (raw: Iterable<string | null | undefined>): string[] => {
  const seen = new Set<string>()
  const out: string[] = []
  for (const item of raw) {
    if (typeof item !== 'string') {
      continue
    }
    const url = item.trim()
    if (!url.startsWith('http://') && !url.startsWith('https://')) {
      continue
    }
    if (seen.has(url)) {
      continue
    }
    seen.add(url)
    out.push(url)
  }
  return out
}

export const deriveSourceUrlsFromFacts = (
  facts: FactRow[] | undefined,
  existing: string[] | undefined,
  sources?: SourceRow[]
): string[] => {
  const fromExisting = dedupeHttpSourceUrls(existing ?? [])
  if (fromExisting.length > 0) {
    return fromExisting
  }

  if (sources && sources.length > 0) {
    return dedupeHttpSourceUrls(sources.map((source) => source.url))
  }

  if (!facts?.length) {
    return []
  }

  return dedupeHttpSourceUrls(facts.map((fact) => fact.url))
}

/** Optimistic user bubble appended the instant a turn is sent (and rebuilt on replay). */
export const buildUserMessage = (
  messageId: number,
  query: string,
  mentions?: ChatMention[]
): ChatMessage => ({
  id: messageId,
  role: 'user',
  content: query,
  mentions: mentions && mentions.length > 0 ? mentions : undefined,
  timestamp: getTimeCode(),
})

/** Strategist placeholder that streams thinking/answer until the turn commits. */
export const buildLoadingMessage = (messageId: number, thinkingStartTime: number): ChatMessage => ({
  id: messageId,
  role: 'strategist',
  content: '',
  timestamp: getTimeCode(),
  isLoading: true,
  streamVersion: 'langgraph_runtime_v2',
  sseComplete: false,
  thinkingSteps: [],
  runTimeline: [],
  thinkingStartTime,
  parts: EMPTY_PARTS,
  facts: [],
  sources: [],
  artifacts: [],
  proposalGroups: [],
  toolPermissions: [],
  usage: null,
  durationMs: null,
  verifiedClaims: [],
  formulaFactIds: {},
  selectedFactId: null,
})

export const buildChatHistoryFromHistory = (
  history: SessionHistoryItem[],
  startingMessageId = Date.now()
): ChatMessage[] => {
  const messages: ChatMessage[] = []
  let msgId = startingMessageId

  for (const item of history) {
    const timestamp = formatSessionTimestamp(item.created_at)
    const succeeded = item.success !== false
    const thinkingSteps = normalizeThinkingTimeline(item.thinking_steps)
    const hasThinkingSteps = thinkingSteps.length > 0
    const firstStepTimestamp =
      typeof thinkingSteps[0]?.timestamp === 'number' && thinkingSteps[0].timestamp > 0
        ? thinkingSteps[0].timestamp
        : null
    const thinkingStartTime =
      typeof item.thinking_start_ms === 'number'
        ? item.thinking_start_ms
        : (firstStepTimestamp ?? new Date(item.created_at).getTime())
    const restoredDurationMs =
      typeof item.duration_ms === 'number'
        ? item.duration_ms
        : durationMsFromRunCompletedHistory(item.thinking_steps)

    const sourceUrls = succeeded && Array.isArray(item.source_urls) ? item.source_urls : []
    const sources = succeeded && Array.isArray(item.sources) ? item.sources : []
    const artifacts = succeeded && Array.isArray(item.artifacts) ? item.artifacts : []
    const proposalGroups = succeeded ? normalizeStoredProposalGroups(item.proposal_groups) : []
    const toolPermissions = succeeded ? normalizeStoredToolPermissions(item.tool_permissions) : []
    const legacyQuestionTimeline: RunTimelineItem[] = toolPermissions.flatMap((permission) =>
      permission.toolName === 'ask_user_question'
        ? [{ kind: 'ask_question', callId: permission.callId, permission }]
        : []
    )
    const references = succeeded && Array.isArray(item.references) ? item.references : []
    const formulas = succeeded ? (item.formulas ?? {}) : {}
    const storedParts = succeeded
      ? stripLegacyTransientParts(normalizeStoredAnalysisParts(item.parts))
      : [...EMPTY_PARTS]
    const facts = succeeded && Array.isArray(item.facts) ? item.facts : []
    const verifiedClaims = succeeded ? normalizeStoredVerifiedClaims(item.verified_claims) : []
    const formulaFactIds = succeeded ? (item.formula_fact_ids ?? {}) : {}
    const feedback = item.feedback_vote === 1 ? 'up' : item.feedback_vote === -1 ? 'down' : null
    const rawMarkdown = isNonEmptyString(item.markdown) ? item.markdown : null
    const markdown = isLegacyTransientAnswerText(rawMarkdown) ? null : rawMarkdown
    const responseSummary = isLegacyTransientAnswerText(item.response_summary)
      ? null
      : item.response_summary
    const parts = succeeded
      ? hasAnalysisParts(storedParts)
        ? storedParts
        : analysisPartsFromMarkdown(markdown ?? responseSummary)
      : [...EMPTY_PARTS]
    const content = succeeded
      ? deriveMarkdownFromParts(parts, facts) || markdown || responseSummary || 'Analysis complete.'
      : failedHistoryContent(item)

    const strategistMessage: ChatMessage = {
      id: msgId + 1,
      role: succeeded ? 'strategist' : 'system',
      content,
      interactionId: item.id,
      streamVersion: item.stream_version ?? null,
      sourceUrls,
      sources,
      artifacts,
      proposalGroups,
      toolPermissions,
      usage: succeeded ? (item.usage ?? null) : null,
      durationMs: succeeded ? restoredDurationMs : null,
      formulas,
      parts,
      facts,
      verifiedClaims,
      formulaFactIds,
      selectedFactId: null,
      feedback,
      feedbackPending: false,
      references,
      timestamp,
      ref: `HIST-${item.id.slice(0, 4).toUpperCase()}`,
      thinkingSteps: hasThinkingSteps ? thinkingSteps : undefined,
      thinkingStartTime: hasThinkingSteps ? thinkingStartTime : undefined,
      runTimeline: legacyQuestionTimeline.length > 0 ? legacyQuestionTimeline : undefined,
    }

    const askUserQuestionDecisionMeta = isAskUserQuestionDecisionHistoryRow(item)
      ? historyToolPermissionMetadata(item)
      : null

    const mergedAskUserQuestionDecision = askUserQuestionDecisionMeta
      ? mergeAskUserQuestionDecisionIntoPreviousMessage(messages, {
          callId: askUserQuestionDecisionMeta.callId,
          strategistMessage,
          toolPermissions,
        })
      : false

    if (askUserQuestionDecisionMeta && mergedAskUserQuestionDecision) {
      continue
    }

    messages.push({
      id: msgId,
      role: 'user',
      content: historyUserContent(item),
      mentions: historyMentions(item),
      interactionId: item.id,
      timestamp,
    })
    messages.push(strategistMessage)
    msgId += 2

    const resolvedToolPermissions = toolPermissions.filter(
      (permission) => permission.status !== 'pending'
    )
    for (const permission of resolvedToolPermissions) {
      for (let index = messages.length - 2; index >= 0; index -= 1) {
        const candidate = messages[index]
        if (candidate.role !== 'strategist' || !candidate.toolPermissions?.length) {
          continue
        }
        if (!candidate.toolPermissions.some((existing) => existing.callId === permission.callId)) {
          continue
        }
        candidate.toolPermissions = upsertToolPermissions(candidate.toolPermissions, permission)
        if (permission.toolName === 'ask_user_question') {
          candidate.runTimeline = mergeRunTimelineItems(candidate.runTimeline, [
            { kind: 'ask_question', callId: permission.callId, permission },
          ])
        }
        break
      }
    }
  }

  return messages
}
