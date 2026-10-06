import * as Sentry from '@sentry/react'
import {
  type DiagnosticAttachment,
  diagnosticValue,
  enrichSentryEvent,
} from '../../../packages/telemetry/sentry'

const PREFERENCES_KEY = 'vestry_telemetry_preferences_v1'
const INSTALLATION_ID_KEY = 'vestry_installation_id_v1'
const PRIVACY_NOTICE_KEY = 'vestry_privacy_notice_v1'
const MAX_RECENT_EVENTS = 20
const TELEMETRY_EVENT_NAMES = [
  'app_started',
  'app_ready',
  'app_start_failed',
  'auth_started',
  'auth_completed',
  'auth_failed',
  'onboarding_started',
  'onboarding_completed',
  'account_created',
  'import_started',
  'import_completed',
  'import_failed',
  'chat_run_started',
  'chat_run_completed',
  'chat_run_interrupted',
  'chat_run_failed',
  'proposal_reviewed',
  'feedback_opened',
  'feedback_submitted',
  'feedback_queued',
  'feedback_failed',
  'sidecar_start_failed',
  'sidecar_restarted',
  'update_available',
  'update_installed',
  'update_failed',
  'telemetry_preference_changed',
] as const
const SAFE_METRIC_ATTRIBUTE_KEYS = new Set([
  'app_version',
  'architecture',
  'beta_cohort',
  'build_sha',
  'duration_bucket',
  'error_code',
  'feature_area',
  'locale',
  'platform',
  'result',
  'runtime_mode',
])
const AI_TOKEN_METRICS = [
  ['input_tokens', 'vestry.ai.run.input_tokens'],
  ['cached_input_tokens', 'vestry.ai.run.cached_input_tokens'],
  ['output_tokens', 'vestry.ai.run.output_tokens'],
  ['reasoning_tokens', 'vestry.ai.run.reasoning_tokens'],
] as const

export interface TelemetryPreferences {
  productAnalytics: boolean
  crashReports: boolean
  includeDiagnosticsByDefault: boolean
}

export type TelemetryEventName = (typeof TELEMETRY_EVENT_NAMES)[number]

export interface TelemetryEventProperties {
  session_id?: string
  run_id?: string
  stage?: string
  app_version?: string
  build_sha?: string
  platform?: string
  architecture?: string
  locale?: string
  runtime_mode?: string
  beta_cohort?: string
  duration_bucket?: string
  result?: string
  error_code?: string
  feature_area?: string
  input_tokens?: number
  cached_input_tokens?: number
  output_tokens?: number
  reasoning_tokens?: number
}

export interface RecentTelemetryEvent {
  name: TelemetryEventName
  result?: string
  error_code?: string
  occurred_at: string
}

// Initial choices in the privacy notice. Collection still requires persisted consent.
export const DEFAULT_TELEMETRY_CHOICES: TelemetryPreferences = {
  productAnalytics: true,
  crashReports: true,
  includeDiagnosticsByDefault: false,
}

const defaults: TelemetryPreferences = {
  productAnalytics: false,
  crashReports: false,
  includeDiagnosticsByDefault: false,
}

let preferences = readPreferences()
let sentryInitialized = false
let diagnosticUser: { id: string; username: string } | null = null

export function setTelemetryUser(user: { id: string; username: string } | null): void {
  const changed = diagnosticUser?.id !== user?.id
  diagnosticUser = user
  if (changed) {
    recentEvents.length = 0
    if (sentryInitialized) {
      Sentry.getIsolationScope().clearBreadcrumbs()
      Sentry.getIsolationScope().setLastEventId(undefined)
    }
  }
  if (sentryInitialized) Sentry.setUser(user ?? { id: getInstallationId() })
  void window.vestryDesktop?.setTelemetryUser?.(user).catch(() => {
    // A diagnostics IPC failure cannot change the authenticated session.
  })
}
let commonProperties: TelemetryEventProperties = {
  build_sha: import.meta.env.VITE_BUILD_SHA || undefined,
  locale: typeof navigator === 'undefined' ? undefined : navigator.language,
  runtime_mode: import.meta.env.VITE_VESTRY_RUNTIME_MODE || 'server',
  beta_cohort: import.meta.env.VITE_BETA_COHORT || 'beta',
}
const recentEvents: RecentTelemetryEvent[] = []

function safeStorageGet(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function safeStorageSet(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Storage can be unavailable in hardened/private contexts.
  }
}

function readPreferences(): TelemetryPreferences {
  if (!hasTelemetryConsent()) return defaults
  const raw = safeStorageGet(PREFERENCES_KEY)
  if (!raw) return defaults
  try {
    const parsed = JSON.parse(raw) as Partial<TelemetryPreferences>
    return {
      productAnalytics: parsed.productAnalytics ?? defaults.productAnalytics,
      crashReports: parsed.crashReports ?? defaults.crashReports,
      includeDiagnosticsByDefault:
        parsed.includeDiagnosticsByDefault ?? defaults.includeDiagnosticsByDefault,
    }
  } catch {
    return defaults
  }
}

export function hasTelemetryConsent(): boolean {
  return safeStorageGet(PRIVACY_NOTICE_KEY) === 'accepted'
}

export function getInstallationId(): string {
  const existing = safeStorageGet(INSTALLATION_ID_KEY)
  if (existing && /^[0-9a-f-]{36}$/i.test(existing)) return existing
  const next = crypto.randomUUID()
  safeStorageSet(INSTALLATION_ID_KEY, next)
  return next
}

export function resetInstallationId(): string {
  const next = crypto.randomUUID()
  safeStorageSet(INSTALLATION_ID_KEY, next)
  if (sentryInitialized && !diagnosticUser) Sentry.setUser({ id: next })
  return next
}

export function getTelemetryPreferences(): TelemetryPreferences {
  return { ...preferences }
}

export async function setTelemetryPreferences(next: TelemetryPreferences): Promise<void> {
  await window.vestryDesktop?.setTelemetryPreferences({
    productAnalytics: next.productAnalytics,
    crashReports: next.crashReports,
    consentGranted: true,
  })
  preferences = { ...next }
  safeStorageSet(PREFERENCES_KEY, JSON.stringify(preferences))
  safeStorageSet(PRIVACY_NOTICE_KEY, 'accepted')
  if ((preferences.productAnalytics || preferences.crashReports) && !sentryInitialized) {
    initializeSentry()
  }
  captureTelemetryEvent('telemetry_preference_changed', {
    result: `${Number(next.productAnalytics)}${Number(next.crashReports)}${Number(next.includeDiagnosticsByDefault)}`,
  })
}

function safeMetricAttributes(
  name: TelemetryEventName,
  properties: TelemetryEventProperties
): Record<string, string | number | boolean> {
  const attributes: Record<string, string | number | boolean> = { event_name: name }
  for (const [key, value] of Object.entries({ ...commonProperties, ...properties })) {
    if (!SAFE_METRIC_ATTRIBUTE_KEYS.has(key)) continue
    if (typeof value === 'string') attributes[key] = value.slice(0, 128)
    else if (typeof value === 'number' && Number.isFinite(value)) attributes[key] = value
    else if (typeof value === 'boolean') attributes[key] = value
  }
  return attributes
}

function captureAiUsageMetrics(
  properties: TelemetryEventProperties,
  attributes: Record<string, string | number | boolean>
): void {
  const aiAttributes = Object.fromEntries(
    Object.entries(attributes).filter(([key]) =>
      ['app_version', 'beta_cohort', 'event_name', 'result'].includes(key)
    )
  )
  for (const [property, metricName] of AI_TOKEN_METRICS) {
    const value = properties[property]
    if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) continue
    Sentry.metrics.distribution(metricName, value, {
      unit: 'none',
      attributes: aiAttributes,
    })
  }
}

function initializeSentry(): void {
  const dsn = import.meta.env.VITE_SENTRY_DSN as string | undefined
  if (!dsn || sentryInitialized) return
  Sentry.init({
    dsn,
    environment: import.meta.env.VITE_SENTRY_ENVIRONMENT || 'beta',
    release: import.meta.env.VITE_SENTRY_RELEASE || undefined,
    sampleRate: 1,
    enableLogs: true,
    beforeSendLog: (log) => (preferences.crashReports ? log : null),
    maxBreadcrumbs: 100,
    maxValueLength: 16384,
    normalizeDepth: 8,
    profilesSampleRate: 0,
    replaysOnErrorSampleRate: 0,
    replaysSessionSampleRate: 0,
    sendClientReports: true,
    sendDefaultPii: false,
    tracesSampleRate: 0,
    beforeSend: (event, hint) => {
      if (!preferences.crashReports) return null
      return enrichSentryEvent(
        event as unknown as Record<string, unknown>,
        hint
      ) as unknown as typeof event
    },
    integrations: (integrations) =>
      // Consecutive failures with the same stack can belong to different
      // requests. Keep each occurrence; Sentry groups them server-side.
      integrations.filter(
        (integration) =>
          !['BrowserSession', 'Dedupe', 'EventFilters', 'InboundFilters'].includes(integration.name)
      ),
  })
  Sentry.setUser(diagnosticUser ?? { id: getInstallationId() })
  Sentry.setTags(
    Object.fromEntries(
      Object.entries(commonProperties).filter(
        (entry): entry is [string, string] => typeof entry[1] === 'string'
      )
    )
  )
  sentryInitialized = true
}

export async function initializeTelemetry(): Promise<void> {
  if (window.vestryDesktop) {
    try {
      const desktopPreferences = await window.vestryDesktop.getTelemetryPreferences()
      if (desktopPreferences.consentGranted) {
        safeStorageSet(PRIVACY_NOTICE_KEY, 'accepted')
        preferences = {
          ...preferences,
          productAnalytics: desktopPreferences.productAnalytics,
          crashReports: desktopPreferences.crashReports,
        }
      } else {
        preferences = { ...defaults }
        safeStorageSet(PRIVACY_NOTICE_KEY, 'pending')
      }
      safeStorageSet(PREFERENCES_KEY, JSON.stringify(preferences))
    } catch {
      // Electron owns desktop consent; cached renderer choices cannot grant it.
      preferences = { ...defaults }
    }
  }
  if (preferences.productAnalytics || preferences.crashReports) initializeSentry()
  if (window.vestryDesktop) {
    try {
      const info = await window.vestryDesktop.getAppInfo()
      commonProperties = {
        ...commonProperties,
        app_version: info.version,
        platform: info.platform,
        architecture: info.architecture,
      }
      if (sentryInitialized) {
        Sentry.setTags(
          Object.fromEntries(
            Object.entries(commonProperties).filter(
              (entry): entry is [string, string] => typeof entry[1] === 'string'
            )
          )
        )
      }
    } catch {
      // Telemetry enrichment must never block app startup.
    }
  }
}

export function captureTelemetryEvent(
  name: TelemetryEventName,
  properties: TelemetryEventProperties = {}
): void {
  recentEvents.push({
    name,
    result: properties.result,
    error_code: properties.error_code,
    occurred_at: new Date().toISOString(),
  })
  if (recentEvents.length > MAX_RECENT_EVENTS) recentEvents.shift()
  if (sentryInitialized) {
    Sentry.addBreadcrumb({ category: 'vestry', message: name, data: properties, level: 'info' })
    if (preferences.crashReports && name.startsWith('chat_run_')) {
      Sentry.logger.info(name, { ...properties })
    }
  }
  if (!preferences.productAnalytics) return
  if (!sentryInitialized) initializeSentry()
  if (!sentryInitialized) return
  const attributes = safeMetricAttributes(name, properties)
  Sentry.metrics.count('vestry.product.event', 1, { attributes })
  if (name.startsWith('chat_run_')) captureAiUsageMetrics(properties, attributes)
}

export function captureTelemetryError(
  error: unknown,
  errorCode: string,
  context: Record<string, unknown> = {},
  attachments: DiagnosticAttachment[] = []
): string | null {
  if (!sentryInitialized) return null
  const tags: Record<string, string> = { error_code: errorCode }
  for (const key of [
    'run_id',
    'session_id',
    'request_id',
    'call_id',
    'tool_name',
    'stage',
    'endpoint',
    'method',
    'backend_state',
  ]) {
    const value = context[key]
    if (typeof value === 'string' || typeof value === 'number') tags[key] = String(value)
  }
  const eventId = Sentry.captureException(error, {
    captureContext: { tags, contexts: { operation: context } },
    ...(attachments.length ? { attachments } : {}),
  })
  if (preferences.crashReports) {
    Sentry.logger.error(`${errorCode}: ${error instanceof Error ? error.message : String(error)}`, {
      ...tags,
      event_id: eventId,
      diagnostics: JSON.stringify(diagnosticValue(context)),
    })
  }
  return eventId
}

export function captureTelemetryFeedback(
  message: string,
  reference: {
    feedbackId: string
    sessionId?: string
    interactionId?: string
    callId?: string
    toolName?: string
    eventId?: string
  }
): string | null {
  if (!sentryInitialized || !preferences.crashReports) return null
  // Never attach the global lastEventId: it may belong to a different run/user.
  try {
    return Sentry.captureFeedback(
      {
        message,
        associatedEventId: reference.eventId,
        source: 'vestry-beta-feedback',
        tags: {
          feedback_id: reference.feedbackId,
          ...(reference.sessionId ? { session_id: reference.sessionId } : {}),
          ...(reference.interactionId ? { interaction_id: reference.interactionId } : {}),
          ...(reference.callId ? { call_id: reference.callId } : {}),
          ...(reference.toolName ? { tool_name: reference.toolName } : {}),
        },
      },
      { includeReplay: false }
    )
  } catch (error) {
    // The optional diagnostic copy must not prevent hosted feedback submission.
    console.warn('Sentry feedback capture failed', error)
    return null
  }
}

export function getRecentTelemetryEvents(): RecentTelemetryEvent[] {
  return recentEvents.map((event) => ({ ...event }))
}

export function getLastSentryEventId(): string | null {
  if (!preferences.crashReports || !sentryInitialized) return null
  return Sentry.lastEventId() || null
}
