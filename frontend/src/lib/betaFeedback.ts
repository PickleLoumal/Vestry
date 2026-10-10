import {
  FeedbackDeliveryError,
  type FeedbackPayload,
  captureTelemetryEvent,
  getLastSentryEventId,
  getRecentTelemetryEvents,
  sendTelemetryFeedback,
} from '@/lib/telemetry'

// Keep the shipped outbox so upgrades retain feedback queued while offline.
const DB_NAME = 'vestry-beta-feedback'
const STORE_NAME = 'outbox'
const MAX_QUEUE_SIZE = 20
const QUEUE_TTL_MS = 7 * 24 * 60 * 60 * 1000
const QUEUE_CHANGED_EVENT = 'vestry:feedback-queued'

let queueMutationTail: Promise<void> = Promise.resolve()
const flushesInFlight = new Map<string, Promise<void>>()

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
  /** Selected "what went wrong" tags included with the feedback. */
  reasons?: BetaFeedbackReason[]
  message: string
  includeDiagnostics: boolean
  ownerId: string
  context?: BetaFeedbackContext
}

export interface BetaFeedbackReceipt {
  id: string
  shortId: string
  state: 'received' | 'queued_offline'
  createdAt: string
}

interface QueuedFeedback {
  id: string
  payload: FeedbackPayload
  createdAt: string
  expiresAt: string
  attempts: number
  nextAttemptAt: string
  state: 'pending' | 'failed'
  lastErrorCode?: string
}

interface LegacyQueuedFeedback extends Omit<QueuedFeedback, 'payload'> {
  ownerId?: string
  payload: Record<string, unknown>
}

function restoreQueuedFeedback(item: QueuedFeedback | LegacyQueuedFeedback): QueuedFeedback {
  if ('ownerId' in item.payload) return item as QueuedFeedback
  const legacy = item as LegacyQueuedFeedback
  const payload = legacy.payload
  return {
    ...item,
    state: item.state ?? 'pending',
    payload: {
      id: item.id.replaceAll('-', ''),
      ownerId: legacy.ownerId ?? '',
      message: String(payload.message ?? ''),
      category: String(payload.category ?? 'other'),
      source: String(payload.source ?? 'settings'),
      reasons: Array.isArray(payload.reasons) ? payload.reasons as string[] : [],
      diagnostics: payload.diagnostics as FeedbackPayload['diagnostics'],
      context: payload.diagnostics ? payload.context as FeedbackPayload['context'] : undefined,
    },
  }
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
        ((request.result as (QueuedFeedback | LegacyQueuedFeedback)[]) ?? []).map(restoreQueuedFeedback).sort(
          (left, right) => Date.parse(left.createdAt) - Date.parse(right.createdAt)
        )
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

async function invoke(payload: FeedbackPayload): Promise<BetaFeedbackReceipt> {
  const id = await sendTelemetryFeedback(payload)
  return {
    id,
    shortId: id.slice(0, 8).toUpperCase(),
    state: 'received',
    createdAt: new Date().toISOString(),
  }
}

function submissionErrorCode(error: unknown): string {
  if (error instanceof FeedbackDeliveryError)
    return error.status ? `http_${error.status}` : 'network_error'
  return 'submission_rejected'
}

export async function submitBetaFeedback(
  submission: BetaFeedbackSubmission
): Promise<BetaFeedbackReceipt> {
  const ownerId = submission.ownerId.trim()
  if (!ownerId) throw new Error('Sign in before sending beta feedback')
  const idempotencyKey = crypto.randomUUID().replaceAll('-', '')
  const payload: FeedbackPayload = {
    id: idempotencyKey,
    ownerId,
    message: submission.message.trim(),
    category: submission.category,
    source: submission.source,
    reasons: submission.reasons ?? [],
    diagnostics: submission.includeDiagnostics ? await buildDiagnostics() : null,
    context:
      submission.includeDiagnostics && submission.context
        ? {
            session_id: submission.context.sessionId,
            interaction_id: submission.context.interactionId,
            message_id: submission.context.messageId,
            call_id: submission.context.callId,
            tool_name: submission.context.toolName,
          }
        : undefined,
  }
  try {
    const receipt = await invoke(payload)
    captureTelemetryEvent('feedback_submitted', {
      feature_area: submission.source,
      result: receipt.state,
    })
    return receipt
  } catch (error) {
    if (!(error instanceof FeedbackDeliveryError && error.retryable)) throw error
    return withQueueMutation(async () => {
      const active = await pruneExpired(await readQueue())
      if (active.length >= MAX_QUEUE_SIZE)
        throw new Error('Feedback outbox is full', { cause: error })
      const createdAt = new Date().toISOString()
      await putQueued({
        id: idempotencyKey,
        payload,
        createdAt,
        expiresAt: new Date(Date.now() + QUEUE_TTL_MS).toISOString(),
        attempts: 0,
        nextAttemptAt: new Date(Date.now() + 30_000).toISOString(),
        state: 'pending',
      })
      window.dispatchEvent(new Event(QUEUE_CHANGED_EVENT))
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
    if (item.payload.ownerId !== ownerId) continue
    if (item.state === 'failed') continue
    if (Date.parse(item.nextAttemptAt) > Date.now()) continue
    try {
      await invoke(item.payload)
      await deleteQueued(item.id)
    } catch (error) {
      if (!(error instanceof FeedbackDeliveryError && error.retryable)) {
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

/** Retry only when work is due; an empty outbox has no timer. */
export function startBetaFeedbackQueue(ownerId?: string): () => void {
  let stopped = false
  let running = false
  let requested = false
  let timer: ReturnType<typeof setTimeout> | undefined

  const wake = () => {
    if (stopped) return
    requested = true
    clearTimeout(timer)
    if (running) return
    void run()
  }
  const run = async () => {
    running = true
    try {
      do {
        requested = false
        if (ownerId) await flushBetaFeedbackQueue(ownerId)
        else await pruneExpiredBetaFeedbackQueue()
        if (stopped) return
        const queue = await readQueue()
        if (stopped) return
        const dueAt = Math.min(
          ...queue.flatMap((item) => [
            Date.parse(item.expiresAt),
            ...(item.payload.ownerId === ownerId && item.state === 'pending'
              ? [Date.parse(item.nextAttemptAt)]
              : []),
          ])
        )
        if (!requested && Number.isFinite(dueAt)) {
          timer = setTimeout(wake, Math.max(0, dueAt - Date.now()))
        }
      } while (requested && !stopped)
    } catch {
      // A storage failure is retried at the next enqueue, reconnect, or startup.
    } finally {
      running = false
    }
  }

  window.addEventListener('online', wake)
  window.addEventListener(QUEUE_CHANGED_EVENT, wake)
  wake()
  return () => {
    stopped = true
    clearTimeout(timer)
    window.removeEventListener('online', wake)
    window.removeEventListener(QUEUE_CHANGED_EVENT, wake)
  }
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
    .filter((item) => item.payload.ownerId === ownerId)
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
