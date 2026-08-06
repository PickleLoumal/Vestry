import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { getApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import type {
  CsvReviewResolutionItem,
  CsvReviewResolutionResultEvent,
  CsvReviewResolutionRun,
} from './types'

const WS_MARKER_SUBPROTOCOL = 'vestry.v1'
const MAX_RECONNECT_DELAY_MS = 8_000
const SNAPSHOT_ACK_DEADLINE_MS = 10_000
const PERMANENT_CLOSE_CODES = new Set([4400, 4401, 4402, 4403, 4404])
const CAPABILITY_IDS = new Set([
  'mapping_parser',
  'source_account_currency',
  'type_semantic',
  'category',
  'transfer_relationship',
  'fx_settlement',
  'duplicate',
  'recurring',
  'ledger_precision',
  'unsupported_review_capability',
])
const ACTION_KINDS = new Set([
  'classify_row',
  'set_disposition',
  'set_currency',
  'set_settlement',
  'decide_duplicate',
  'review_recurring',
  'update_mapping',
  'confirm_entities',
])
const SCOPE_KINDS = new Set([
  'row',
  'row_group',
  'session',
  'duplicate_match',
  'recurring_candidate',
])
const ITEM_STATUSES = new Set(['resolved', 'needs_user', 'accepted', 'rejected', 'stale'])
const TERMINAL_ROW_STATUSES = new Set(['ready', 'needs_user', 'accepted', 'stale', 'failed'])
const ROW_STATUSES = new Set([
  'unprocessed',
  'queued',
  'working',
  'ready',
  'needs_user',
  'accepted',
  'stale',
  'failed',
])

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function hasOnlyKeys(value: Record<string, unknown>, allowed: readonly string[]): boolean {
  const keys = new Set(allowed)
  return Object.keys(value).every((key) => keys.has(key))
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
}

function isNullableString(value: unknown): value is string | null {
  return typeof value === 'string' || value === null
}

function isOptionalNullableString(value: unknown): boolean {
  return value === undefined || isNullableString(value)
}

function isOptionalNullableDay(value: unknown): boolean {
  return (
    value === undefined ||
    value === null ||
    (typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= 31)
  )
}

function isCurrencyCode(value: unknown): boolean {
  return typeof value === 'string' && /^[A-Z]{3}$/.test(value)
}

function isPositiveDecimalString(value: unknown): boolean {
  return typeof value === 'string' && /^\d+(?:\.\d+)?$/.test(value) && /[1-9]/.test(value)
}

function isOptionalNullablePositiveDecimal(value: unknown): boolean {
  return value === undefined || value === null || isPositiveDecimalString(value)
}

function isOptionalNullableInteger(value: unknown, minimum: number): boolean {
  return (
    value === undefined ||
    value === null ||
    (typeof value === 'number' && Number.isInteger(value) && value >= minimum)
  )
}

function isRecurringSchedule(value: unknown): boolean {
  if (
    !isRecord(value) ||
    typeof value.effective_from !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}$/.test(value.effective_from) ||
    typeof value.timezone !== 'string' ||
    value.timezone.length === 0
  ) {
    return false
  }
  if (value.frequency === 'weekly') {
    return (
      hasOnlyKeys(value, ['frequency', 'effective_from', 'timezone', 'weekday']) &&
      typeof value.weekday === 'number' &&
      Number.isInteger(value.weekday) &&
      value.weekday >= 0 &&
      value.weekday <= 6
    )
  }
  if (!['monthly', 'quarterly', 'yearly'].includes(String(value.frequency))) return false
  const allowed = ['frequency', 'effective_from', 'timezone', 'day_mode', 'day_of_month']
  if (value.frequency === 'quarterly') allowed.push('quarter_phase_month')
  if (value.frequency === 'yearly') allowed.push('month_of_year')
  if (!hasOnlyKeys(value, allowed)) return false
  if (!['day_of_month', 'end_of_month'].includes(String(value.day_mode))) return false
  if (value.day_mode === 'day_of_month') {
    if (
      typeof value.day_of_month !== 'number' ||
      !Number.isInteger(value.day_of_month) ||
      value.day_of_month < 1 ||
      value.day_of_month > 31
    ) {
      return false
    }
  } else if (value.day_of_month !== undefined && value.day_of_month !== null) {
    return false
  }
  if (
    value.frequency === 'quarterly' &&
    (typeof value.quarter_phase_month !== 'number' ||
      !Number.isInteger(value.quarter_phase_month) ||
      value.quarter_phase_month < 1 ||
      value.quarter_phase_month > 3)
  ) {
    return false
  }
  return !(
    value.frequency === 'yearly' &&
    (typeof value.month_of_year !== 'number' ||
      !Number.isInteger(value.month_of_year) ||
      value.month_of_year < 1 ||
      value.month_of_year > 12)
  )
}

function hasValidRecurringCommonDetails(value: Record<string, unknown>): boolean {
  return (
    (value.name === undefined ||
      value.name === null ||
      (typeof value.name === 'string' && value.name.length > 0)) &&
    (value.currency === undefined || value.currency === null || isCurrencyCode(value.currency))
  )
}

function isRecurringActionDetails(classification: string, value: unknown): boolean {
  if (!isRecord(value)) return false
  if (classification === 'not_recurring') return Object.keys(value).length === 0
  if (!hasValidRecurringCommonDetails(value)) return false
  if (classification === 'subscription') {
    return (
      hasOnlyKeys(value, ['name', 'currency', 'amount', 'schedule']) &&
      isOptionalNullablePositiveDecimal(value.amount) &&
      (value.schedule === undefined ||
        value.schedule === null ||
        isRecurringSchedule(value.schedule))
    )
  }
  if (classification !== 'installment') return false
  if (
    !hasOnlyKeys(value, [
      'name',
      'currency',
      'frequency',
      'amount_basis',
      'amount',
      'fee_basis',
      'fee_amount',
      'installments_total',
      'installments_paid',
      'start_date',
    ]) ||
    !(
      value.frequency === undefined ||
      value.frequency === null ||
      ['weekly', 'monthly', 'yearly'].includes(String(value.frequency))
    ) ||
    !(
      value.amount_basis === undefined ||
      value.amount_basis === null ||
      [
        'repayment_total',
        'repayment_per_period',
        'principal_total',
        'principal_per_period',
      ].includes(String(value.amount_basis))
    ) ||
    !isOptionalNullablePositiveDecimal(value.amount) ||
    !(
      value.fee_basis === undefined ||
      value.fee_basis === null ||
      ['none', 'total', 'per_period'].includes(String(value.fee_basis))
    ) ||
    !isOptionalNullablePositiveDecimal(value.fee_amount) ||
    !isOptionalNullableInteger(value.installments_total, 2) ||
    !isOptionalNullableInteger(value.installments_paid, 0) ||
    !(
      value.start_date === undefined ||
      value.start_date === null ||
      (typeof value.start_date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value.start_date))
    )
  ) {
    return false
  }
  if (value.fee_basis === 'none' && value.fee_amount !== undefined && value.fee_amount !== null) {
    return false
  }
  return !(
    typeof value.installments_total === 'number' &&
    typeof value.installments_paid === 'number' &&
    value.installments_paid >= value.installments_total
  )
}

function hasValidRecurringConfirmedFields(classification: string, value: unknown): boolean {
  if (!isStringArray(value) || new Set(value).size !== value.length) return false
  const allowed =
    classification === 'subscription'
      ? new Set(['recurring_type', 'schedule'])
      : classification === 'installment'
        ? new Set([
            'recurring_type',
            'frequency',
            'amount_basis',
            'amount',
            'fee_basis',
            'fee_amount',
            'installments_total',
            'installments_paid',
          ])
        : classification === 'not_recurring'
          ? new Set(['recurring_type'])
          : null
  return Boolean(allowed && value.every((field) => allowed.has(field)))
}

function isExistingAccountReference(value: unknown): boolean {
  return (
    isRecord(value) &&
    value.reference_kind === 'existing_account' &&
    hasOnlyKeys(value, ['reference_kind', 'id', 'name', 'currency']) &&
    typeof value.id === 'string' &&
    value.id.length > 0 &&
    typeof value.name === 'string' &&
    value.name.length > 0 &&
    isCurrencyCode(value.currency)
  )
}

function isPendingAccountReference(value: unknown): boolean {
  if (!isRecord(value) || typeof value.name !== 'string' || typeof value.currency !== 'string') {
    return false
  }
  return (
    value.reference_kind === 'pending_account' &&
    hasOnlyKeys(value, [
      'reference_kind',
      'proposal_key',
      'name',
      'currency',
      'account_type',
      'card_last4',
      'card_network',
      'statement_day',
      'payment_due_day',
    ]) &&
    typeof value.proposal_key === 'string' &&
    value.proposal_key.length > 0 &&
    value.name.length > 0 &&
    isCurrencyCode(value.currency) &&
    ['asset', 'liability', 'credit_card'].includes(String(value.account_type)) &&
    (value.card_last4 === undefined ||
      value.card_last4 === null ||
      (typeof value.card_last4 === 'string' && /^\d{4}$/.test(value.card_last4))) &&
    (value.card_network === undefined ||
      value.card_network === null ||
      (typeof value.card_network === 'string' && value.card_network.length > 0)) &&
    isOptionalNullableDay(value.statement_day) &&
    isOptionalNullableDay(value.payment_due_day)
  )
}

function isAccountEntityReference(value: unknown): boolean {
  return isExistingAccountReference(value) || isPendingAccountReference(value)
}

function isExistingCategoryReference(value: unknown): boolean {
  return (
    isRecord(value) &&
    value.reference_kind === 'existing_category' &&
    hasOnlyKeys(value, ['reference_kind', 'id', 'name', 'path', 'transaction_type']) &&
    typeof value.id === 'string' &&
    value.id.length > 0 &&
    typeof value.name === 'string' &&
    value.name.length > 0 &&
    isStringArray(value.path) &&
    value.path.length > 0 &&
    ['expense', 'income'].includes(String(value.transaction_type))
  )
}

function isPendingCategoryReference(value: unknown): boolean {
  return (
    isRecord(value) &&
    value.reference_kind === 'pending_category' &&
    hasOnlyKeys(value, ['reference_kind', 'proposal_key', 'name', 'path', 'transaction_type']) &&
    typeof value.proposal_key === 'string' &&
    value.proposal_key.length > 0 &&
    typeof value.name === 'string' &&
    value.name.length > 0 &&
    isStringArray(value.path) &&
    value.path.length > 0 &&
    value.path.at(-1) === value.name &&
    ['expense', 'income'].includes(String(value.transaction_type))
  )
}

function isCategoryEntityReference(value: unknown): boolean {
  return isExistingCategoryReference(value) || isPendingCategoryReference(value)
}

function isOptionalReference(value: unknown, validator: (candidate: unknown) => boolean): boolean {
  return value === undefined || value === null || validator(value)
}

function isScope(value: unknown): boolean {
  if (!isRecord(value) || !SCOPE_KINDS.has(String(value.kind))) return false
  if (!hasOnlyKeys(value, ['kind', 'row_ids', 'target_id'])) return false
  if (!isStringArray(value.row_ids) || !isNullableString(value.target_id)) return false
  if (new Set(value.row_ids).size !== value.row_ids.length) return false
  if (value.kind === 'session') return value.row_ids.length === 0 && value.target_id === null
  if (value.kind === 'row') return value.row_ids.length === 1 && value.target_id === null
  if (value.kind === 'row_group') return value.row_ids.length >= 2
  return value.row_ids.length > 0 && Boolean(value.target_id)
}

function isAction(value: unknown): boolean {
  if (!isRecord(value) || !ACTION_KINDS.has(String(value.kind))) return false
  switch (value.kind) {
    case 'classify_row':
      return (
        hasOnlyKeys(value, [
          'kind',
          'transaction_type',
          'source_account',
          'category',
          'destination_account',
        ]) &&
        ['expense', 'income', 'transfer'].includes(String(value.transaction_type)) &&
        isOptionalReference(value.source_account, isExistingAccountReference) &&
        isOptionalReference(value.category, isExistingCategoryReference) &&
        isOptionalReference(value.destination_account, isExistingAccountReference)
      )
    case 'set_disposition':
      return (
        hasOnlyKeys(value, ['kind', 'decision']) &&
        ['include', 'exclude'].includes(String(value.decision))
      )
    case 'set_currency':
      return hasOnlyKeys(value, ['kind', 'currency']) && isCurrencyCode(value.currency)
    case 'set_settlement':
      return (
        hasOnlyKeys(value, ['kind', 'settled_amount', 'settled_currency', 'confirmed']) &&
        typeof value.settled_amount === 'string' &&
        /^(?:\d+(?:\.\d*)?|\.\d+)$/.test(value.settled_amount) &&
        /[1-9]/.test(value.settled_amount) &&
        isCurrencyCode(value.settled_currency) &&
        value.confirmed === true
      )
    case 'decide_duplicate':
      return (
        hasOnlyKeys(value, ['kind', 'match_transaction_id', 'decision']) &&
        typeof value.match_transaction_id === 'string' &&
        ['confirmed_duplicate', 'not_duplicate'].includes(String(value.decision))
      )
    case 'review_recurring':
      return (
        hasOnlyKeys(value, [
          'kind',
          'candidate_id',
          'classification',
          'details',
          'confirmed_fields',
        ]) &&
        typeof value.candidate_id === 'string' &&
        value.candidate_id.length > 0 &&
        ['subscription', 'installment', 'not_recurring'].includes(String(value.classification)) &&
        isRecurringActionDetails(String(value.classification), value.details) &&
        hasValidRecurringConfirmedFields(String(value.classification), value.confirmed_fields)
      )
    case 'update_mapping':
      return (
        hasOnlyKeys(value, ['kind', 'mapping', 'reanalyze']) &&
        isRecord(value.mapping) &&
        value.reanalyze === true
      )
    case 'confirm_entities':
      return (
        hasOnlyKeys(value, ['kind', 'entity_kind', 'assignments']) &&
        ['account', 'category'].includes(String(value.entity_kind)) &&
        Array.isArray(value.assignments) &&
        value.assignments.length > 0 &&
        value.assignments.every((assignment, index, assignments) => {
          if (!isRecord(assignment)) return false
          if (
            !hasOnlyKeys(assignment, ['row_id', 'field', 'source_value', 'entity']) ||
            typeof assignment.row_id !== 'string' ||
            !['account', 'counter_account', 'category'].includes(String(assignment.field)) ||
            typeof assignment.source_value !== 'string' ||
            assignment.source_value.length === 0
          ) {
            return false
          }
          const assignmentKind = assignment.field === 'category' ? 'category' : 'account'
          if (assignmentKind !== value.entity_kind) return false
          const identity = `${assignment.row_id}\u0000${assignment.field}\u0000${assignment.source_value}`
          const firstMatchingIndex = assignments.findIndex(
            (candidate) =>
              isRecord(candidate) &&
              `${candidate.row_id}\u0000${candidate.field}\u0000${candidate.source_value}` ===
                identity
          )
          if (firstMatchingIndex !== index) return false
          return assignment.field === 'category'
            ? isCategoryEntityReference(assignment.entity)
            : isAccountEntityReference(assignment.entity)
        })
      )
    default:
      return false
  }
}

function isRequiredInput(value: unknown): boolean {
  return (
    isRecord(value) &&
    hasOnlyKeys(value, ['reason_code', 'fields', 'prompt']) &&
    typeof value.reason_code === 'string' &&
    value.reason_code.length > 0 &&
    Array.isArray(value.fields) &&
    value.fields.every((field) => typeof field === 'string') &&
    typeof value.prompt === 'string' &&
    value.prompt.length > 0
  )
}

interface CsvReviewResolutionStreamHandlers {
  onSnapshot: (run: CsvReviewResolutionRun) => void
  onResult: (event: CsvReviewResolutionResultEvent) => void
  onProtocolError?: (error: Error) => void
}

function websocketUrl(sessionId: string, runId: string): string {
  const apiBase = getApiBaseUrl()
  const absoluteBase = apiBase.startsWith('http') ? apiBase : `${window.location.origin}${apiBase}`
  return `${absoluteBase.replace(/^http/, 'ws')}/imports/${encodeURIComponent(sessionId)}/review-resolution-runs/${encodeURIComponent(runId)}/ws`
}

function isResolutionItem(value: unknown): value is CsvReviewResolutionItem {
  if (!value || typeof value !== 'object') return false
  const item = value as Partial<CsvReviewResolutionItem>
  if (
    !hasOnlyKeys(value as Record<string, unknown>, [
      'id',
      'run_id',
      'row_id',
      'capability_id',
      'scope',
      'action',
      'required_input',
      'basis',
      'contract_version',
      'idempotency_key',
      'atomic_group_id',
      'source',
      'provider',
      'model',
      'confidence',
      'evidence',
      'status',
    ])
  ) {
    return false
  }
  const hasAction = isAction(item.action)
  const hasRequiredInput = isRequiredInput(item.required_input)
  const capabilityId = typeof item.capability_id === 'string' ? item.capability_id.trim() : ''
  const capabilityIsSafe =
    CAPABILITY_IDS.has(capabilityId) &&
    (capabilityId !== 'unsupported_review_capability' || (hasRequiredInput && !hasAction))
  if (
    !(
      typeof item.id === 'string' &&
      typeof item.run_id === 'string' &&
      (typeof item.row_id === 'string' || item.row_id === null) &&
      capabilityIsSafe &&
      isScope(item.scope) &&
      hasAction !== hasRequiredInput &&
      Boolean(
        item.basis &&
          isRecord(item.basis) &&
          hasOnlyKeys(item.basis, ['fingerprint', 'snapshot']) &&
          typeof item.basis.fingerprint === 'string' &&
          isRecord(item.basis.snapshot)
      ) &&
      item.contract_version === 'csv-review-action-v1' &&
      typeof item.idempotency_key === 'string' &&
      isNullableString(item.atomic_group_id) &&
      ['deterministic', 'resolution_agent'].includes(String(item.source)) &&
      isOptionalNullableString(item.provider) &&
      isOptionalNullableString(item.model) &&
      (item.confidence === null ||
        (typeof item.confidence === 'number' && Number.isFinite(item.confidence))) &&
      isNullableString(item.evidence) &&
      ITEM_STATUSES.has(String(item.status))
    )
  ) {
    return false
  }
  return Boolean(item.scope && (item.scope.kind === 'session') === (item.row_id === null))
}

function isRun(value: unknown): value is CsvReviewResolutionRun {
  if (!value || typeof value !== 'object') return false
  if (
    !hasOnlyKeys(value as Record<string, unknown>, [
      'id',
      'session_id',
      'base_session_version',
      'selection_hash',
      'selected_row_ids',
      'status',
      'provider',
      'model',
      'provider_mode',
      'stage',
      'row_statuses',
      'resolution_status_counts',
      'token_usage',
      'trajectory',
      'prompt_version',
      'error',
      'items',
      'created_at',
      'updated_at',
    ])
  ) {
    return false
  }
  const run = value as Partial<CsvReviewResolutionRun>
  return (
    typeof run.id === 'string' &&
    typeof run.session_id === 'string' &&
    typeof run.base_session_version === 'number' &&
    typeof run.selection_hash === 'string' &&
    isStringArray(run.selected_row_ids) &&
    ['queued', 'working', 'ready', 'failed'].includes(String(run.status)) &&
    typeof run.provider === 'string' &&
    typeof run.model === 'string' &&
    typeof run.provider_mode === 'string' &&
    ['queued', 'routing', 'model', 'persisting', 'ready', 'failed', 'transport_failed'].includes(
      String(run.stage)
    ) &&
    Array.isArray(run.items) &&
    run.items.every(isResolutionItem) &&
    isRecord(run.row_statuses) &&
    Object.values(run.row_statuses).every((status) => ROW_STATUSES.has(String(status))) &&
    isRecord(run.resolution_status_counts) &&
    isRecord(run.token_usage) &&
    Array.isArray(run.trajectory) &&
    typeof run.prompt_version === 'string' &&
    isNullableString(run.error) &&
    typeof run.created_at === 'string' &&
    typeof run.updated_at === 'string'
  )
}

function isResolutionResult(value: unknown): value is CsvReviewResolutionResultEvent {
  if (!value || typeof value !== 'object') return false
  if (
    !hasOnlyKeys(value as Record<string, unknown>, [
      'event',
      'contract_version',
      'run_id',
      'session_id',
      'affected_row_ids',
      'row_statuses',
      'items',
      'resolution_status_counts',
      'persisted_at',
      'published_at',
    ])
  ) {
    return false
  }
  const event = value as Partial<CsvReviewResolutionResultEvent>
  return (
    event.event === 'resolution_result' &&
    event.contract_version === 'csv-review-action-v1' &&
    typeof event.run_id === 'string' &&
    typeof event.session_id === 'string' &&
    Array.isArray(event.affected_row_ids) &&
    event.affected_row_ids.every((rowId) => typeof rowId === 'string') &&
    isRecord(event.row_statuses) &&
    Object.values(event.row_statuses).every((status) => ROW_STATUSES.has(String(status))) &&
    Array.isArray(event.items) &&
    event.items.every(isResolutionItem) &&
    isRecord(event.resolution_status_counts) &&
    Object.values(event.resolution_status_counts).every(
      (count) => typeof count === 'number' && Number.isInteger(count) && count >= 0
    ) &&
    typeof event.persisted_at === 'string' &&
    isNullableString(event.published_at)
  )
}

export function subscribeCsvReviewResolution(
  sessionId: string,
  runId: string,
  handlers: CsvReviewResolutionStreamHandlers
): () => void {
  let socket: WebSocket | null = null
  let reconnectTimer: number | undefined
  let snapshotAckTimer: number | undefined
  let reconnectAttempt = 0
  let closed = false
  let terminal = false
  let pendingErrorDetail: string | null = null
  let selectedRowIds: string[] = []
  let rowStatuses: Record<string, CsvReviewResolutionRun['row_statuses'][string]> = {}

  const reportProtocolError = (message: string) => {
    handlers.onProtocolError?.(new Error(message))
  }

  const clearSnapshotAckTimer = () => {
    if (snapshotAckTimer === undefined) return
    window.clearTimeout(snapshotAckTimer)
    snapshotAckTimer = undefined
  }

  const terminate = (message: string) => {
    if (terminal || closed) return
    terminal = true
    clearSnapshotAckTimer()
    if (reconnectTimer !== undefined) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = undefined
    }
    reportProtocolError(message)
    socket?.close(1000)
  }

  const markTerminal = () => {
    terminal = true
    clearSnapshotAckTimer()
    if (reconnectTimer !== undefined) {
      window.clearTimeout(reconnectTimer)
      reconnectTimer = undefined
    }
  }

  const selectedRowsAreTerminal = () =>
    selectedRowIds.length > 0 &&
    selectedRowIds.every((rowId) => TERMINAL_ROW_STATUSES.has(String(rowStatuses[rowId])))

  const scheduleReconnect = () => {
    if (closed || terminal || reconnectTimer !== undefined) return
    const delay = Math.min(500 * 2 ** reconnectAttempt, MAX_RECONNECT_DELAY_MS)
    reconnectAttempt += 1
    reconnectTimer = window.setTimeout(() => {
      reconnectTimer = undefined
      void connect()
    }, delay)
  }

  const handleSnapshot = (value: unknown) => {
    if (!isRun(value)) {
      terminate('CSV resolution stream returned an invalid snapshot')
      return
    }
    clearSnapshotAckTimer()
    if (value.id !== runId || value.session_id !== sessionId) {
      terminate('CSV resolution stream returned a snapshot for another run')
      return
    }
    selectedRowIds = value.selected_row_ids
    rowStatuses = { ...value.row_statuses }
    handlers.onSnapshot(value)
    if (['ready', 'failed'].includes(value.status) || selectedRowsAreTerminal()) markTerminal()
  }

  const handleResult = (value: unknown) => {
    if (!isResolutionResult(value)) {
      terminate('CSV resolution stream returned an invalid resolution result')
      return
    }
    if (value.run_id !== runId || value.session_id !== sessionId) {
      terminate('CSV resolution stream returned a result for another run')
      return
    }
    rowStatuses = { ...rowStatuses, ...value.row_statuses }
    handlers.onResult(value)
    if (selectedRowsAreTerminal()) markTerminal()
  }

  const handleMessage = (message: Record<string, unknown>) => {
    switch (message.type) {
      case 'heartbeat':
        return
      case 'snapshot':
        handleSnapshot(message.run)
        return
      case 'event':
        handleResult(message.data)
        return
      case 'error':
        // Error frames carry human-readable context; the close code remains
        // the sole retry authority (4400–4404 permanent, 1011 transient).
        pendingErrorDetail = String(message.detail || 'CSV resolution stream failed')
        return
      default:
        terminate('CSV resolution stream returned an unknown message')
    }
  }

  const connect = async () => {
    const token = isLocalAppMode() ? '' : ((await getSupabaseAccessToken()) ?? '')
    if (closed) return
    const current = new WebSocket(websocketUrl(sessionId, runId), [WS_MARKER_SUBPROTOCOL])
    socket = current
    current.onopen = () => {
      if (socket !== current) return
      reconnectAttempt = 0
      pendingErrorDetail = null
      current.send(
        JSON.stringify({
          op: 'subscribe',
          // biome-ignore lint/style/useNamingConvention: WebSocket wire fields follow the backend contract.
          ...(token ? { access_token: token } : {}),
        })
      )
      clearSnapshotAckTimer()
      snapshotAckTimer = window.setTimeout(() => {
        if (socket !== current) return
        terminate('CSV resolution stream did not acknowledge the run')
      }, SNAPSHOT_ACK_DEADLINE_MS)
    }
    current.onmessage = ({ data }) => {
      if (socket !== current || typeof data !== 'string') return
      let message: Record<string, unknown>
      try {
        message = JSON.parse(data) as Record<string, unknown>
      } catch {
        terminate('CSV resolution stream returned invalid JSON')
        return
      }
      handleMessage(message)
    }
    current.onerror = () => {
      // The close event owns reconnection so one network failure has one retry.
    }
    current.onclose = (event) => {
      if (socket !== current) return
      socket = null
      clearSnapshotAckTimer()
      const errorDetail = pendingErrorDetail
      pendingErrorDetail = null
      if (event.code === 1000) {
        if (!terminal && !closed) {
          terminate(
            'CSV resolution stream closed before all selected rows reached a terminal status'
          )
        }
        return
      }
      if (PERMANENT_CLOSE_CODES.has(event.code)) {
        terminate(event.reason || errorDetail || `CSV resolution stream closed (${event.code})`)
        return
      }
      scheduleReconnect()
    }
  }

  void connect()
  return () => {
    closed = true
    clearSnapshotAckTimer()
    if (reconnectTimer !== undefined) window.clearTimeout(reconnectTimer)
    socket?.close(1000)
    socket = null
  }
}
