import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import {
  captureTelemetryEvent,
  captureTelemetryFeedback,
  getInstallationId,
  getLastSentryEventId,
  getRecentTelemetryEvents,
} from '@/lib/telemetry'
import { UserApiError, userClient } from '@/lib/userClient'
import { isLocalAppMode } from '@/shared/api/runtime'

const DB_NAME = 'vestry-beta-feedback'
const STORE_NAME = 'outbox'
const MAX_QUEUE_SIZE = 20
const QUEUE_TTL_MS = 7 * 24 * 60 * 60 * 1000

interface FeedbackPolicy {
  enabled: boolean
  maxQueuedItems: number
  queueTtlMs: number
}

const DEFAULT_FEEDBACK_POLICY: FeedbackPolicy = {
  enabled: true,
  maxQueuedItems: MAX_QUEUE_SIZE,
  queueTtlMs: QUEUE_TTL_MS,
}

let queueMutationTail: Promise<void> = Promise.resolve()
const flushesInFlight = new Map<string, Promise<void>>()

class InvalidFeedbackReceiptError extends Error {
  constructor() {
    super('Feedback service returned an invalid receipt')
    this.name = 'InvalidFeedbackReceiptError'
  }
}

export type BetaFeedbackCategory = 'bug' | 'idea' | 'question' | 'ai_response' | 'other'
export type BetaFeedbackSource = 'help_menu' | 'settings' | 'thumbs_down'
export type BetaFeedbackReason =
  | 'incorrect'
  | 'unclear'
  | 'missing_context'
  | 'tool_data_problem'
  | 'other'

export interface BetaFeedbackContext {
  sessionId?: string
  interactionId?: string
  messageId?: string
  callId?: string
  toolName?: string
}

export interface BetaFeedbackSubmission {
  category: BetaFeedbackCategory
  source: BetaFeedbackSource
  /** Selected "what went wrong" tags; stored as a constrained PostgreSQL array. */
  reasons?: BetaFeedbackReason[]
  /** @deprecated Prefer `reasons`. Kept for older callers / queued payloads. */
  reason?: BetaFeedbackReason
  message: string
  allowContact: boolean
  includeDiagnostics: boolean
  ownerId: string
  context?: BetaFeedbackContext
}

const REASON_ORDER: readonly BetaFeedbackReason[] = [
  'incorrect',
  'unclear',
  'missing_context',
  'tool_data_problem',
  'other',
]

function normalizeFeedbackReasons(
  submission: Pick<BetaFeedbackSubmission, 'reason' | 'reasons'>
): BetaFeedbackReason[] {
  const fromList = submission.reasons ?? []
  const fromLegacy = submission.reason ? [submission.reason] : []
  const seen = new Set<BetaFeedbackReason>()
  for (const item of [...fromList, ...fromLegacy]) {
    if (REASON_ORDER.includes(item)) seen.add(item)
  }
  return REASON_ORDER.filter((item) => seen.has(item))
}

export interface BetaFeedbackReceipt {
  id: string
  shortId: string
  state: 'received' | 'queued_for_notification' | 'queued_offline'
  createdAt: string
}

interface QueuedFeedback {
  id: string
  ownerId?: string
  payload: Record<string, unknown>
  createdAt: string
  expiresAt: string
  attempts: number
  nextAttemptAt: string
  state: 'pending' | 'failed'
  lastErrorCode?: string
}

async function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1)
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE_NAME)) {
        request.result.createObjectStore(STORE_NAME, { keyPath: 'id' })
      }
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

async function readQueue(): Promise<QueuedFeedback[]> {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readonly')
    const request = tx.objectStore(STORE_NAME).getAll()
    request.onsuccess = () =>
      resolve(
        ((request.result as QueuedFeedback[]) ?? [])
          .map((item) => ({ ...item, state: item.state ?? 'pending' }))
          .sort((left, right) => Date.parse(left.createdAt) - Date.parse(right.createdAt))
      )
    request.onerror = () => reject(request.error)
    tx.oncomplete = () => db.close()
  })
}

async function putQueued(item: QueuedFeedback): Promise<void> {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite')
    tx.objectStore(STORE_NAME).put(item)
    tx.oncomplete = () => {
      db.close()
      resolve()
    }
    tx.onerror = () => reject(tx.error)
  })
}

async function deleteQueued(id: string): Promise<void> {
  const db = await openDb()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(STORE_NAME, 'readwrite')
    tx.objectStore(STORE_NAME).delete(id)
    tx.oncomplete = () => {
      db.close()
      resolve()
    }
    tx.onerror = () => reject(tx.error)
  })
}

async function withQueueMutation<T>(operation: () => Promise<T>): Promise<T> {
  const previous = queueMutationTail
  let release: () => void = () => undefined
  queueMutationTail = new Promise<void>((resolve) => {
    release = resolve
  })
  await previous
  try {
    return await operation()
  } finally {
    release()
  }
}

async function pruneExpired(queue: QueuedFeedback[]): Promise<QueuedFeedback[]> {
  const active: QueuedFeedback[] = []
  for (const item of queue) {
    if (Date.parse(item.expiresAt) <= Date.now()) await deleteQueued(item.id)
    else active.push(item)
  }
  return active
}

function feedbackPolicy(
  config: { enabled: boolean; maxQueuedItems: number; queueTtlDays: number } | undefined
): FeedbackPolicy {
  if (!config) return DEFAULT_FEEDBACK_POLICY
  const maxQueuedItems = Number.isFinite(config.maxQueuedItems)
    ? Math.min(MAX_QUEUE_SIZE, Math.max(1, Math.floor(config.maxQueuedItems)))
    : MAX_QUEUE_SIZE
  const queueTtlDays = Number.isFinite(config.queueTtlDays)
    ? Math.min(7, Math.max(1, Math.floor(config.queueTtlDays)))
    : 7
  return {
    enabled: config.enabled === true,
    maxQueuedItems,
    queueTtlMs: queueTtlDays * 24 * 60 * 60 * 1000,
  }
}

async function buildDiagnostics(): Promise<Record<string, unknown>> {
  const [appInfo, backendStatus] = await Promise.all([
    window.vestryDesktop?.getAppInfo().catch(() => null) ?? null,
    window.vestryDesktop?.getBackendStatus().catch(() => null) ?? null,
  ])
  return {
    schema_version: 1,
    app_version: appInfo?.version,
    architecture: appInfo?.architecture,
    locale: navigator.language,
    sidecar_state: backendStatus?.state,
    error_codes: backendStatus?.lastError ? ['desktop_backend_failed'] : [],
    recent_events: getRecentTelemetryEvents(),
    sentry_event_id: getLastSentryEventId(),
  }
}

export async function previewFeedbackDiagnostics(): Promise<Record<string, unknown>> {
  return buildDiagnostics()
}

async function toPayload(
  submission: BetaFeedbackSubmission,
  idempotencyKey: string
): Promise<{ payload: Record<string, unknown>; policy: FeedbackPolicy }> {
  const appInfo = await window.vestryDesktop?.getAppInfo().catch(() => null)
  const reasons = normalizeFeedbackReasons(submission)
  return {
    policy: feedbackPolicy(appInfo?.feedback),
    payload: {
      idempotency_key: idempotencyKey,
      category: submission.category,
      source: submission.source,
      reasons,
      message: submission.message.trim(),
      allow_contact: submission.allowContact,
      installation_id: getInstallationId(),
      app_version: appInfo?.version,
      build_sha: import.meta.env.VITE_BUILD_SHA || undefined,
      platform: appInfo?.platform || navigator.platform,
      architecture: appInfo?.architecture,
      locale: navigator.language,
      diagnostics: submission.includeDiagnostics ? await buildDiagnostics() : null,
      context: submission.context
        ? {
            session_id: submission.context.sessionId,
            interaction_id: submission.context.interactionId,
            message_id: submission.context.messageId,
          }
        : undefined,
    },
  }
}

async function invoke(payload: Record<string, unknown>): Promise<BetaFeedbackReceipt> {
  const appInfo = await window.vestryDesktop?.getAppInfo().catch(() => null)
  const configuredApiUrl = appInfo?.feedback.apiUrl?.trim()
  if (isLocalAppMode() && !configuredApiUrl) {
    throw new Error('Feedback service is not configured in this desktop build')
  }
  const endpoint = configuredApiUrl
    ? `${configuredApiUrl.replace(/\/$/, '')}/feedback`
    : '/feedback'
  const accessToken = await getSupabaseAccessToken()
  if (!accessToken) {
    throw new UserApiError(401, 'Sign in before sending beta feedback', {
      detail: 'Missing Supabase access token',
    })
  }
  const data = await userClient.post<unknown>(endpoint, payload, {
    headers: { Authorization: `Bearer ${accessToken}` },
  })
  const receipt =
    typeof data === 'object' && data !== null ? (data as Record<string, unknown>) : null
  if (
    receipt === null ||
    typeof receipt.id !== 'string' ||
    typeof receipt.shortId !== 'string' ||
    (receipt.state !== 'received' && receipt.state !== 'queued_for_notification') ||
    typeof receipt.createdAt !== 'string' ||
    Number.isNaN(Date.parse(receipt.createdAt))
  ) {
    throw new InvalidFeedbackReceiptError()
  }
  return receipt as unknown as BetaFeedbackReceipt
}

function apiErrorStatus(error: unknown): number | null {
  return error instanceof UserApiError ? error.status : null
}

function isRetryableSubmissionError(error: unknown): boolean {
  if (error instanceof UserApiError) {
    const status = apiErrorStatus(error)
    return status === 408 || status === 425 || (status !== null && status >= 500)
  }
  return (
    error instanceof TypeError || (error instanceof DOMException && error.name === 'AbortError')
  )
}

function isRetryableQueuedError(error: unknown): boolean {
  if (isRetryableSubmissionError(error)) return true
  const status = apiErrorStatus(error)
  return status === 401 || status === 429
}

function submissionErrorCode(error: unknown): string {
  const status = apiErrorStatus(error)
  if (status !== null) return `http_${status}`
  if (error instanceof TypeError) return 'network_error'
  return 'submission_rejected'
}

export async function submitBetaFeedback(
  submission: BetaFeedbackSubmission
): Promise<BetaFeedbackReceipt> {
  const ownerId = submission.ownerId.trim()
  if (!ownerId) throw new Error('Sign in before sending beta feedback')
  const idempotencyKey = crypto.randomUUID()
  const { payload, policy } = await toPayload(submission, idempotencyKey)
  if (!policy.enabled) throw new Error('Beta feedback is disabled in this build')
  if (submission.includeDiagnostics) {
    captureTelemetryFeedback(submission.message.trim(), {
      feedbackId: idempotencyKey,
      ...submission.context,
    })
  }
  try {
    const receipt = await invoke(payload)
    captureTelemetryEvent('feedback_submitted', {
      feature_area: submission.source,
      result: receipt.state,
    })
    return receipt
  } catch (error) {
    if (!isRetryableSubmissionError(error)) throw error
    return withQueueMutation(async () => {
      const active = await pruneExpired(await readQueue())
      if (active.length >= policy.maxQueuedItems)
        throw new Error('Feedback outbox is full', { cause: error })
      const createdAt = new Date().toISOString()
      await putQueued({
        id: idempotencyKey,
        ownerId,
        payload,
        createdAt,
        expiresAt: new Date(Date.now() + policy.queueTtlMs).toISOString(),
        attempts: 0,
        nextAttemptAt: new Date(Date.now() + 30_000).toISOString(),
        state: 'pending',
      })
      captureTelemetryEvent('feedback_queued', {
        feature_area: submission.source,
        result: 'offline',
      })
      return { id: idempotencyKey, shortId: 'Pending', state: 'queued_offline', createdAt }
    })
  }
}

async function flushQueueOnce(ownerId: string): Promise<void> {
  const queue = await readQueue()
  for (const item of queue) {
    if (Date.parse(item.expiresAt) <= Date.now()) {
      await deleteQueued(item.id)
      continue
    }
    if (item.ownerId !== ownerId) continue
    if (item.state === 'failed') continue
    if (Date.parse(item.nextAttemptAt) > Date.now()) continue
    try {
      await invoke(item.payload)
      await deleteQueued(item.id)
    } catch (error) {
      if (!isRetryableQueuedError(error)) {
        await putQueued({
          ...item,
          state: 'failed',
          lastErrorCode: submissionErrorCode(error),
        })
        continue
      }
      const attempts = item.attempts + 1
      const delayMs = Math.min(60 * 60 * 1000, 30_000 * 2 ** attempts)
      await putQueued({
        ...item,
        attempts,
        lastErrorCode: submissionErrorCode(error),
        nextAttemptAt: new Date(Date.now() + delayMs).toISOString(),
      })
      break
    }
  }
}

export function flushBetaFeedbackQueue(ownerId: string): Promise<void> {
  const existing = flushesInFlight.get(ownerId)
  if (existing) return existing
  const pending = flushQueueOnce(ownerId).finally(() => {
    flushesInFlight.delete(ownerId)
  })
  flushesInFlight.set(ownerId, pending)
  return pending
}

export async function pruneExpiredBetaFeedbackQueue(): Promise<void> {
  await withQueueMutation(async () => {
    await pruneExpired(await readQueue())
  })
}

export async function listQueuedFeedback(
  ownerId: string
): Promise<
  Pick<
    QueuedFeedback,
    'id' | 'createdAt' | 'expiresAt' | 'attempts' | 'nextAttemptAt' | 'state' | 'lastErrorCode'
  >[]
> {
  const queue = await withQueueMutation(async () => pruneExpired(await readQueue()))
  return queue
    .filter((item) => item.ownerId === ownerId)
    .map(({ id, createdAt, expiresAt, attempts, nextAttemptAt, state, lastErrorCode }) => ({
      id,
      createdAt,
      expiresAt,
      attempts,
      nextAttemptAt,
      state,
      lastErrorCode,
    }))
}

export function requestBetaFeedback(
  source: BetaFeedbackSource,
  category?: BetaFeedbackCategory,
  context?: BetaFeedbackContext
): void {
  window.dispatchEvent(
    new CustomEvent('vestry:open-feedback', { detail: { source, category, context } })
  )
}
