import { sha256 } from '@noble/hashes/sha256'
import { bytesToHex } from '@noble/hashes/utils'
import { enrichSentryEvent, type SentryHint } from './sentry'

type RecordValue = Record<string, unknown>
type Entry = { family: string; scope: string; eventId?: string }
type State = Record<string, Entry>
export interface SentryReportStorage {
  read(): string | null
  write(value: string): void
}
const object = (value: unknown): RecordValue =>
  value !== null && typeof value === 'object' ? value as RecordValue : {}
const hash = (value: unknown) => bytesToHex(sha256(JSON.stringify(value)))
// Recovery belongs to a session for these lifecycle failures. Other diagnostics
// retain one sample per signature/release, independent of volatile identities.
const SESSION_RECOVERY_FAMILIES = new Set(['chat_ws_disconnected', 'ws_session_bootstrap_failed'])

/** Use the failure's code location and validation shape, never its request/data IDs. */
export function sentryFailureIdentity(event: RecordValue, hint: SentryHint = {}) {
  const tags = { ...object(event.tags), ...object(object(hint.captureContext).tags) }
  const contexts = { ...object(event.contexts), ...object(object(hint.captureContext).contexts) }
  const operation = object(contexts.operation)
  const original = object(hint.originalException)
  const failure = object(original.vestryFailure)
  const identity = object(failure.identity)
  const issues = (original.issues ?? object(original.zodError).issues) as RecordValue[] | undefined
  const validation = Array.isArray(issues) ? [...new Set(issues.map(issue => JSON.stringify([
    issue.code,
    Array.isArray(issue.path) ? issue.path.map(part => typeof part === 'number' ? '*' : part) : issue.path,
    issue.expected,
    issue.code === 'custom' ? issue.message : undefined,
  ])))].sort() : undefined
  const exceptions = object(event.exception).values as RecordValue[] | undefined
  const signatures = (exceptions ?? []).map(error => {
    const frames = (object(error.stacktrace).frames ?? []) as RecordValue[]
    const owned = frames.filter(frame => frame.in_app !== false)
    const locations = (owned.length ? owned : frames).slice(-5).map(frame => [
      String(frame.filename ?? '').replace(/^https?:\/\/[^/]+/, '').split('?')[0],
      frame.function, frame.lineno, frame.colno,
    ])
    // Validation messages embed bad input; use their structured shape instead.
    // Other messages distinguish different failures thrown on the same line.
    return [error.type, locations, validation ? undefined : error.value]
  })
  const family = String(tags.error_code ?? object(event.logentry).message ?? failure.operation ?? 'exception')
  const sessionId = identity.session_id ?? tags.session_id ?? operation.session_id ?? null
  const scope = hash(sessionId)
  return {
    family,
    scope,
    key: hash([
      'v1', event.release, tags.build_sha, event.environment, family,
      failure.operation, identity.schema_version, identity.method ?? operation.method,
      tags.cause_error_code, validation,
      signatures.length ? signatures : event.message ?? object(event.logentry).formatted,
      ...(sessionId !== null && SESSION_RECOVERY_FAMILIES.has(family) ? [scope] : []),
    ]),
  }
}

/** First sample per failure/release, scoped by session for recoverable outages. */
export class SentryEventPolicy {
  private state: State = {}
  private stored: string | null = null
  private suppressed = new Map<string, number>()
  private storage?: SentryReportStorage

  constructor(storage?: SentryReportStorage) { this.storage = storage }

  private read(): State {
    try {
      const value = this.storage?.read() ?? null
      if (value !== null && value !== this.stored) {
        this.state = object(JSON.parse(value)) as State
        this.stored = value
      }
    } catch { /* Storage unavailable: retain the runtime's existing report state. */ }
    return this.state
  }

  private write(): void {
    try {
      const value = JSON.stringify(this.state)
      this.storage?.write(value)
      this.stored = value
    } catch { /* Do not turn a reporting-storage failure into another event. */ }
  }

  beforeSend = (event: RecordValue, hint: SentryHint = {}): RecordValue | null => {
    if (event.type && event.type !== 'error') return enrichSentryEvent(event, hint)
    const { key, family, scope } = sentryFailureIdentity(event, hint)
    const state = this.read()
    if (state[key]) {
      this.suppressed.set(key, (this.suppressed.get(key) ?? 0) + 1)
      return null
    }
    state[key] = { family, scope, eventId: event.event_id as string | undefined }
    // Claim before enrichment: repeated errors do not serialize attachments.
    this.write()
    event.tags = { ...object(event.tags), failure_signature: key }
    return enrichSentryEvent(event, hint)
  }

  recovered(family: string, sessionId?: string): void {
    const state = this.read()
    const scope = sessionId === undefined ? undefined : hash(sessionId)
    let changed = false
    for (const [key, entry] of Object.entries(state)) {
      if (entry.family === family && (scope === undefined || entry.scope === scope)) {
        delete state[key]
        this.suppressed.delete(key)
        changed = true
      }
    }
    if (changed) this.write()
  }

  afterSend = (event: { event_id?: string }, response: { statusCode?: number }): void => {
    if (!event.event_id || !response.statusCode || response.statusCode < 400) return
    const state = this.read()
    for (const [key, entry] of Object.entries(state)) {
      if (entry.eventId === event.event_id) {
        delete state[key]
        this.write()
        break
      }
    }
  }

  get suppressedCount(): number {
    return [...this.suppressed.values()].reduce((sum, count) => sum + count, 0)
  }
}
