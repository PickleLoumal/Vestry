import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { enrichSentryEvent, type SentryHint } from './sentry'

type RecordValue = Record<string, unknown>
type Entry = { family: string; scope: string; eventId?: string; pendingUntil?: number; queued?: boolean }
type State = Record<string, Entry>
export interface SentryReportStorage {
  read(): string | null
  write(value: string): void
}
const object = (value: unknown): RecordValue =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as RecordValue : {}
const hash = (value: unknown) => bytesToHex(sha256(JSON.stringify(value)))
// Old hashes include variable server and system messages.
const SIGNATURE_VERSION = 3
// A stopped process cannot acknowledge or release an in-flight network request.
const PENDING_LEASE_MS = 60_000
const idFields = [
  'request_id', 'session_id', 'run_id', 'call_id', 'turn_id', 'reference_id', 'job_id', 'user_id',
]
const generatedId = /^(?:[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}|[a-f\d]{24,}|(?:grp|itm|rev|cw|exec)_[a-f\d]{12,}|tr_[a-z\d_-]+|(?:req|call|run|turn|session)_(?=[a-z\d_-]*\d)[a-z\d_-]+)$/i

/** Hash stable code locations and diagnostics while leaving the original event intact. */
export function sentryFailureIdentity(event: RecordValue, hint: SentryHint = {}) {
  const tags = { ...object(event.tags), ...object(object(hint.captureContext).tags) }
  const contexts = { ...object(event.contexts), ...object(object(hint.captureContext).contexts) }
  const operation = object(contexts.operation)
  const original = object(hint.originalException)
  const body = object(original.body)
  const causeCodes = [
    original.code, original.syscall, original.status ?? original.statusCode ?? operation.http_status ?? tags.http_status,
    body.code ?? object(body.detail).code ?? object(body.error).code,
    operation.failure_type, operation.close_code,
  ].map(value => typeof value === 'string' || typeof value === 'number' ? value : undefined)
  const failure = object(original.vestryFailure)
  const identity = object(failure.identity)
  const ids = new Set(idFields.flatMap(field => [identity[field], operation[field], tags[field]])
    // Numeric text such as HTTP 403 or a schema version is meaningful.
    .filter((id): id is string => typeof id === 'string' && /[a-z_-]/i.test(id)))
  function messageTemplate(value: unknown): unknown {
    if (typeof value !== 'string') return value
    return value.replace(/[a-z\d_-]+/gi, token => generatedId.test(token) || ids.has(token) ? '<id>' : token)
  }
  function validationSignature() {
    try {
      const issues = original.issues ?? object(original.zodError).issues
      if (!Array.isArray(issues) || issues.length === 0) return
      const keys = new Set<string>()
      for (const issue of issues) {
        const { code, path, expected, message } = object(issue)
        if (typeof code !== 'string' || !Array.isArray(path) ||
            !path.every(part => typeof part === 'string' || typeof part === 'number') ||
            (expected !== undefined && typeof expected !== 'string') ||
            (code === 'custom' && typeof message !== 'string')) return
        keys.add(JSON.stringify([
          code, path.map(part => typeof part === 'number' ? '*' : messageTemplate(part)), expected,
          code === 'custom' ? messageTemplate(message) : undefined,
        ]))
      }
      return [...keys].sort()
    } catch { /* Non-validator exceptions may expose unrelated or unreadable issue details. */ }
  }
  const validation = validationSignature()
  const exceptions = object(event.exception).values as RecordValue[] | undefined
  const signatures = (exceptions ?? []).map(error => {
    const frames = (object(error.stacktrace).frames ?? []) as RecordValue[]
    const owned = frames.filter(frame => frame.in_app !== false)
    const locations = (owned.length ? owned : frames).slice(-5).map(frame => [
      String(frame.filename ?? '').replace(/^https?:\/\/[^/]+/, '').split('?')[0],
      frame.function, frame.lineno, frame.colno,
    ])
    // Native system calls render user paths in the message. Error code, syscall
    // and the throwing frame distinguish operations without hashing the path.
    const nativeSystemError = original.syscall && original.code && error === exceptions?.at(-1)
    const classified = validation || nativeSystemError || causeCodes.some(value => value !== undefined)
    return [error.type, locations, classified ? undefined : messageTemplate(error.value)]
  })
  const family = String(tags.error_code ?? failure.operation ?? 'exception')
  const sessionId = identity.session_id ?? tags.session_id ?? operation.session_id ?? null
  const scope = hash(sessionId)
  return {
    family,
    scope,
    key: hash([
      SIGNATURE_VERSION, event.release, tags.build_sha, event.environment, family,
      failure.operation, identity.schema_version, identity.method ?? operation.method,
      tags.stage ?? operation.stage, tags.tool_name ?? operation.tool_name, tags.cause_error_code,
      causeCodes,
      validation, signatures.length ? signatures : messageTemplate(
        event.message ?? object(event.logentry).message ?? object(event.logentry).formatted
      ),
      operation.api_route,
      ...(sessionId !== null && family === 'chat_ws_connect_failed' ? [scope] : []),
    ]),
  }
}

/** First sample per failure/release, scoped by session for recoverable outages. */
export class SentryEventPolicy {
  private state: State = {}
  private stored: string | null = null
  private storage?: SentryReportStorage

  constructor(storage?: SentryReportStorage) { this.storage = storage }

  private read(): State {
    try {
      const value = this.storage?.read() ?? null
      if (value !== null && value !== this.stored) {
        const cache = object(JSON.parse(value))
        this.stored = value
        if (cache.version === SIGNATURE_VERSION) {
          this.state = object(cache.claims) as State
        } else {
          this.state = {}
          this.write()
        }
      }
    } catch { /* Storage unavailable: retain the runtime's existing report state. */ }
    return this.state
  }

  private write(): void {
    try {
      const value = JSON.stringify({ version: SIGNATURE_VERSION, claims: this.state })
      this.storage?.write(value)
      this.stored = value
    } catch { /* Do not turn a reporting-storage failure into another event. */ }
  }

  beforeSend = (event: RecordValue, hint: SentryHint = {}): RecordValue | null => {
    // Third-party exceptions can expose throwing getters. The SDK event already
    // contains the type and stack, so it remains usable without that exception.
    hint.attachments = []
    try {
      return this.prepareSample(event, hint)
    } catch {
      try { return this.prepareSample(event, {}) } catch { return null }
    }
  }

  private prepareSample(event: RecordValue, hint: SentryHint): RecordValue | null {
    if (event.type && event.type !== 'error') return enrichSentryEvent(event, hint)
    const { key, family, scope } = sentryFailureIdentity(event, hint)
    const state = this.read()
    const entry = state[key]
    if (entry && (entry.pendingUntil === undefined || entry.pendingUntil > Date.now())) return null
    const prepared = enrichSentryEvent({ ...event, tags: { ...object(event.tags), failure_signature: key } }, hint)
    state[key] = { family, scope, eventId: event.event_id as string | undefined, pendingUntil: Date.now() + PENDING_LEASE_MS }
    // Reserve the sample before the asynchronous transport runs.
    this.write()
    return prepared
  }

  recovered(family: string, sessionId?: string): void {
    const state = this.read()
    const scope = sessionId === undefined ? undefined : hash(sessionId)
    let changed = false
    for (const [key, entry] of Object.entries(state)) {
      if (entry.family === family && (scope === undefined || entry.scope === scope)) {
        delete state[key]
        changed = true
      }
    }
    if (changed) this.write()
  }

  reset(): void {
    if (!Object.keys(this.read()).length) return
    this.state = {}
    this.write()
  }

  reconcileQueue(storedIds: Set<string>): void {
    const state = this.read()
    let changed = false
    for (const [key, entry] of Object.entries(state)) {
      if (entry.queued && entry.eventId && !storedIds.has(entry.eventId)) {
        delete state[key]
        changed = true
      }
    }
    if (changed) this.write()
  }

  private update(event: { event_id?: string }, status: 'queued' | 'delivered' | 'discarded'): void {
    if (!event.event_id) return
    const state = this.read()
    for (const [key, entry] of Object.entries(state)) {
      if (entry.eventId === event.event_id) {
        if (status === 'discarded') delete state[key]
        else {
          const queued = status === 'queued'
          if (entry.pendingUntil === undefined && Boolean(entry.queued) === queued) return
          delete entry.pendingUntil
          if (queued) entry.queued = true
          else delete entry.queued
        }
        this.write()
        return
      }
    }
  }

  queued(event: { event_id?: string }): void { this.update(event, 'queued') }
  discarded(event: { event_id?: string }): void { this.update(event, 'discarded') }

  afterSend = (event: { event_id?: string }, response: { statusCode?: number }): void => {
    if (response.statusCode === undefined) return
    this.update(event, response.statusCode >= 200 && response.statusCode < 300 ? 'delivered' : 'discarded')
  }
}
