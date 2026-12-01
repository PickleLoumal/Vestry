import { prepareAutomaticItems } from '../../../packages/telemetry/sentry'
import { queueReadRetry } from '../../../packages/telemetry/sentry-queue-read-retry'
import { makeFetchTransport } from '@sentry/react'
import {
  envelopeItemTypeToDataCategory,
  isRateLimited,
  makeOfflineTransport,
  parseEnvelope,
  serializeEnvelope,
  updateRateLimits,
  type BaseTransportOptions,
  type Envelope,
  type RateLimits,
  type Transport,
} from '@sentry/core/browser'
import type { SentryEventPolicy } from '../../../packages/telemetry/sentry-event-policy'
import { sanitizeRendererMetrics } from './sentryMetrics'

type Choices = { crashReports: boolean; productAnalytics: boolean }
type Lock = <T>(action: () => T | Promise<T>) => Promise<T>
const explicitFeedback = new WeakSet<Envelope>()

export function submitFeedbackEnvelope(envelope: Envelope): Envelope {
  explicitFeedback.add(envelope)
  return envelope
}

function permitted(envelope: Envelope, choices: Choices): boolean {
  return envelope[1].every(([item]) => {
    if (item.type === 'feedback') return false // Feedback retries belong to the submitting user's outbox.
    if (item.type === 'trace_metric') return choices.productAnalytics
    return choices.crashReports && (item.type === 'event' || item.type === 'client_report')
  })
}

function request<T>(value: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    value.onsuccess = () => resolve(value.result)
    value.onerror = () => reject(value.error)
  })
}

// Use the SDK's shipped database, ordering and serialized envelope format.
// Its default store silently reports success on overflow or a failed write.
async function queueTransaction<T>(
  database: IDBFactory | undefined,
  action: (store: IDBObjectStore) => Promise<T>
) {
  if (!database) throw new Error('Sentry offline storage unavailable')
  const open = database.open('sentry-offline')
  open.onupgradeneeded = () => open.result.createObjectStore('queue')
  const db = await request(open)
  try {
    const transaction = db.transaction('queue', 'readwrite')
    const done = new Promise<void>((resolve, reject) => {
      transaction.oncomplete = () => resolve()
      transaction.onabort = () => reject(transaction.error)
    })
    const [result] = await Promise.all([action(transaction.objectStore('queue')), done])
    return result
  } finally {
    db.close()
  }
}

function eventId(envelope: Envelope) {
  return { event_id: typeof envelope[0].event_id === 'string' ? envelope[0].event_id : undefined }
}

type Serialized = string | Uint8Array
// Only this version was produced after raw reproduction uploads were removed.
type QueueRecord = Serialized | { version?: number; body: Serialized; lease?: string; until?: number }
function wrapped(record: QueueRecord): record is Exclude<QueueRecord, Serialized> {
  return typeof record === 'object' && 'body' in record
}
function restore(body: Serialized) {
  // An IndexedDB implementation or preload bridge can return bytes from another realm.
  return parseEnvelope(
    typeof body === 'string' || body instanceof Uint8Array ? body : Uint8Array.from(body)
  )
}

export function makeRendererTransport(
  policy: SentryEventPolicy,
  lock: Lock,
  preferences: () => Choices,
  network?: (options: BaseTransportOptions) => Transport
) {
  let database: IDBFactory | undefined
  try {
    database = globalThis.indexedDB
  } catch {
    /* Browser storage access can be denied. */
  }
  const readRetry = queueReadRetry()
  let diagnosticGeneration = 0
  let metricGeneration = 0
  async function readAllowed(
    store: IDBObjectStore,
    key: IDBValidKey,
    row: QueueRecord,
    allowed: (env: Envelope) => boolean
  ) {
    // Legacy records can contain source documents or metrics enriched with private
    // scope attributes. Erase them without parsing or materializing their bytes.
    if (!wrapped(row) || row.version !== 2) {
      await request(store.delete(key))
      return
    }
    const body = row.body
    let env: Envelope | undefined
    try {
      env = restore(body)
    } catch {
      /* Remove unreadable records so later envelopes can drain. */
    }
    if (!env || !allowed(env)) {
      if (env) policy.discarded(eventId(env))
      await request(store.delete(key))
      return
    }
    return { env, body }
  }
  async function prune(choices: Choices) {
    if (!choices.crashReports && !choices.productAnalytics) readRetry.reset()
    if (!choices.crashReports) diagnosticGeneration++
    if (!choices.productAnalytics) metricGeneration++
    await lock(async () => {
      if (!choices.crashReports) policy.reset()
      if (!database) return
      const retained = await queueTransaction(database, async (store) => {
        const ids = new Set<string>()
        for (const key of await request(store.getAllKeys())) {
          const report = await readAllowed(store, key, await request(store.get(key)), (env) =>
            permitted(env, choices)
          )
          const id = report && eventId(report.env).event_id
          if (id) ids.add(id)
        }
        return ids
      }).catch(() => undefined) // A failed read is distinct from an empty queue.
      if (retained) policy.reconcileQueue(retained)
    })
  }

  function transport(options: BaseTransportOptions): Transport {
    const base = (network ?? makeFetchTransport)(options)
    let limits: RateLimits = {}
    async function sendComplete(env: Envelope) {
      // Match the SDK category window so a suppressed request is distinguishable from buffer overflow.
      const limited = env[1].filter(([item]) => isRateLimited(limits, envelopeItemTypeToDataCategory(item.type)))
      if (limited.length) {
        for (const [item] of limited) options.recordDroppedEvent('ratelimit_backoff', envelopeItemTypeToDataCategory(item.type))
        return { statusCode: 429 }
      }
      const response = await base.send(env)
      limits = updateRateLimits(limits, response)
      return response
    }
    const reservations = new WeakMap<Envelope, { key: IDBValidKey; lease: string }>()
    const generations = new WeakMap<Envelope, number>()
    const generation = (env: Envelope) =>
      env[1].every(([item]) => item.type === 'trace_metric')
        ? metricGeneration
        : diagnosticGeneration
    function allowed(env: Envelope) {
      if (!generations.has(env)) generations.set(env, generation(env))
      return generations.get(env) === generation(env) && permitted(env, preferences())
    }
    async function settle(env: Envelope, keep: boolean) {
      const reservation = reservations.get(env)
      if (!reservation) return
      await queueTransaction(database, async (store) => {
        const row: QueueRecord | undefined = await request(store.get(reservation.key))
        if (row && wrapped(row) && row.lease === reservation.lease) {
          if (keep) await request(store.put({ version: 2, body: row.body }, reservation.key))
          else await request(store.delete(reservation.key))
        }
      })
    }
    async function storeEnvelope(env: Envelope) {
      await lock(async () => {
        const id = eventId(env)
        try {
          if (!allowed(env)) {
            await settle(env, false)
            policy.discarded(id)
            return
          }
          if (reservations.has(env)) {
            await settle(env, true)
            return
          }
          await queueTransaction(database, async (store) => {
            const keys = (await request(store.getAllKeys())) as number[]
            if (keys.length >= 30) throw new Error('Sentry offline queue is full')
            await request(store.put({ version: 2, body: serializeEnvelope(env) }, Math.max(0, ...keys) + 1))
          })
          policy.queued(id)
        } catch {
          if (!reservations.has(env)) policy.discarded(id)
        }
      })
    }
    async function reserveNext(store: IDBObjectStore) {
      let earliest = Number.POSITIVE_INFINITY
      for (const key of await request(store.getAllKeys())) {
        const record: QueueRecord = await request(store.get(key))
        if (wrapped(record) && record.until && record.until > Date.now()) {
          earliest = Math.min(earliest, record.until)
          continue
        }
        const report = await readAllowed(store, key, record, allowed)
        if (!report) continue
        const lease = crypto.randomUUID()
        await request(store.put({ version: 2, body: report.body, lease, until: Date.now() + 60_000 }, key))
        reservations.set(report.env, { key, lease })
        return report.env
      }
      if (Number.isFinite(earliest))
        setTimeout(() => {
          void offline.flush()
        }, earliest - Date.now())
    }
    const offline = makeOfflineTransport(() => ({
      flush: base.flush,
      send: async (env: Envelope) => {
        if (!allowed(env)) throw new Error('Reporting disabled')
        const response = await sendComplete(env)
        const status = response.statusCode
        // Active rate limits return 429 above. A full SDK buffer can still return {}.
        if (!status || status === 408 || status >= 500)
          throw new Error('Retry Sentry envelope')
        await lock(async () => {
          await settle(env, false)
          policy.afterSend(eventId(env), response)
        })
        if (status < 200 || status >= 300) void offline.flush() // continue draining after a rejected replay
        return response
      },
    }))({
      ...options,
      flushAtStartup: true,
      shouldSend: allowed,
      shouldStore: async (env) => {
        if (allowed(env)) return true
        await lock(async () => {
          await settle(env, false)
          policy.discarded(eventId(env))
        })
        return false
      },
      createStore: () => ({
        push: storeEnvelope,
        unshift: storeEnvelope,
        shift: () => lock(async () => {
          try {
            const envelope = await queueTransaction(database, reserveNext)
            readRetry.reset()
            return envelope
          } catch {
            const choices = preferences()
            if (database && (choices.crashReports || choices.productAnalytics)) {
              readRetry.schedule(() => { void offline.flush() })
            }
          }
        }),
      }),
    })
    window.addEventListener('online', () => {
      void offline.flush()
    })
    return {
      flush: offline.flush,
      send: (env) => {
        sanitizeRendererMetrics(env)
        if (explicitFeedback.has(env) && env[1].length === 1 && env[1][0][0].type === 'feedback')
          return sendComplete(env)
        // Scope attachments are separate envelope items, outside the event processor.
        prepareAutomaticItems(env[1])
        if (!env[1].length) return Promise.resolve({})
        return offline.send(env)
      },
    }
  }
  return { transport, prune }
}
