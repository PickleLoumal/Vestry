import * as Sentry from '@sentry/react'

const PREFERENCES_KEY = 'vestry_telemetry_preferences_v1'
const INSTALLATION_ID_KEY = 'vestry_installation_id_v1'
const PRIVACY_NOTICE_KEY = 'vestry_privacy_notice_v1'
const MAX_RECENT_EVENTS = 20
const SAFE_URL_PATH_SEGMENTS = new Set([
  'accounts',
  'admin',
  'agents',
  'approve',
  'approve-all',
  'auth',
  'automation-runs',
  'automations',
  'budgets',
  'categories',
  'context',
  'feedback',
  'goals',
  'health',
  'history',
  'installments',
  'interactions',
  'items',
  'landing',
  'ledgers',
  'market',
  'me',
  'memory',
  'onboarding',
  'proposal-groups',
  'quant',
  'read-state',
  'reject',
  'sessions',
  'subscriptions',
  'transactions',
  'uploads',
  'user',
  'users',
])
const SAFE_SENTRY_CONTEXT_FIELDS: Record<string, ReadonlySet<string>> = {
  app: new Set(['app_build', 'app_identifier', 'app_name', 'app_version']),
  browser: new Set(['name', 'version']),
  device: new Set(['arch', 'brand', 'family', 'model']),
  electron: new Set(['name', 'version']),
  os: new Set(['build', 'kernel_version', 'name', 'version']),
  runtime: new Set(['name', 'version']),
}
const SAFE_SENTRY_TAG_KEYS = new Set([
  'app_version',
  'architecture',
  'beta_cohort',
  'build_sha',
  'error_code',
  'exit_code',
  'locale',
  'platform',
  'reason',
  'runtime_mode',
  'stage',
])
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

const defaults: TelemetryPreferences = {
  productAnalytics: false,
  crashReports: false,
  includeDiagnosticsByDefault: false,
}

let preferences = readPreferences()
let sentryInitialized = false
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

function scrubUrl(value: string): string {
  try {
    const url = new URL(value, window.location.origin)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return 'app:///:redacted'
    url.search = ''
    url.hash = ''
    const segments = url.pathname
      .split('/')
      .filter(Boolean)
      .map((segment) => (SAFE_URL_PATH_SEGMENTS.has(segment.toLowerCase()) ? segment : ':id'))
      .filter((segment, index, all) => segment !== ':id' || all[index - 1] !== ':id')
    url.pathname = segments.length ? `/${segments.join('/')}` : '/'
    return url.toString()
  } catch {
    return 'app:///:redacted'
  }
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

function scrubFileReference(value: unknown): string | undefined {
  if (typeof value !== 'string' || !value) return undefined
  if (/^https?:/i.test(value)) return scrubUrl(value)
  if (/^(node:|webpack:|app:)/i.test(value) && !value.includes('/Users/')) return value
  const normalized = value.replaceAll('\\', '/')
  const basename = normalized.split('/').filter(Boolean).at(-1)
  return basename ? `app:///${basename}` : undefined
}

function scrubStacktrace(value: unknown): Record<string, unknown> | undefined {
  const stacktrace = asRecord(value)
  if (!stacktrace || !Array.isArray(stacktrace.frames)) return undefined
  const frames = stacktrace.frames.flatMap((candidate) => {
    const frame = asRecord(candidate)
    if (!frame) return []
    const safeFrame: Record<string, unknown> = {}
    const filename = scrubFileReference(frame.filename ?? frame.abs_path)
    if (filename) safeFrame.filename = filename
    for (const key of ['function', 'module', 'lineno', 'colno', 'in_app']) {
      const field = frame[key]
      if (typeof field === 'string' || typeof field === 'number' || typeof field === 'boolean') {
        safeFrame[key] = field
      }
    }
    return [safeFrame]
  })
  return { frames }
}

function scrubException(value: unknown): Sentry.ErrorEvent['exception'] {
  const exception = asRecord(value)
  if (!exception || !Array.isArray(exception.values)) return undefined
  return {
    values: exception.values.flatMap((candidate) => {
      const entry = asRecord(candidate)
      if (!entry) return []
      const stacktrace = scrubStacktrace(entry.stacktrace)
      return [
        {
          type: typeof entry.type === 'string' ? entry.type : 'Error',
          value: 'Application error',
          ...(stacktrace ? { stacktrace } : {}),
        },
      ]
    }),
  }
}

function pickSafeRecord(
  value: unknown,
  allowedKeys: ReadonlySet<string>
): Record<string, unknown> | undefined {
  const record = asRecord(value)
  if (!record) return undefined
  const safe = Object.fromEntries(Object.entries(record).filter(([key]) => allowedKeys.has(key)))
  return Object.keys(safe).length ? safe : undefined
}

function scrubContexts(value: unknown): Record<string, Record<string, unknown>> | undefined {
  const contexts = asRecord(value)
  if (!contexts) return undefined
  const safe = Object.entries(SAFE_SENTRY_CONTEXT_FIELDS).flatMap(([name, fields]) => {
    const context = pickSafeRecord(contexts[name], fields)
    return context ? [[name, context] as const] : []
  })
  return safe.length ? Object.fromEntries(safe) : undefined
}

function scrubSentryEvent(event: Sentry.ErrorEvent): Sentry.ErrorEvent | null {
  if (!preferences.crashReports) return null
  const mutableEvent = event as Sentry.ErrorEvent & Record<string, unknown>
  event.user = event.user?.id ? { id: event.user.id } : undefined
  if (event.request) {
    event.request = { url: event.request.url ? scrubUrl(event.request.url) : undefined }
  }
  event.breadcrumbs = event.breadcrumbs?.map((breadcrumb) => ({
    category: breadcrumb.category,
    level: breadcrumb.level,
    timestamp: breadcrumb.timestamp,
  }))
  event.contexts = scrubContexts(event.contexts) as typeof event.contexts
  event.tags = pickSafeRecord(event.tags, SAFE_SENTRY_TAG_KEYS) as typeof event.tags
  event.exception = scrubException(event.exception)
  if (event.message) event.message = 'Application error'
  delete mutableEvent.extra
  delete mutableEvent.fingerprint
  delete mutableEvent.logentry
  delete mutableEvent.logger
  delete mutableEvent.modules
  delete mutableEvent.server_name
  delete mutableEvent.threads
  delete mutableEvent.transaction
  return event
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
  if (sentryInitialized) Sentry.setUser({ id: next })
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
    enableLogs: false,
    profilesSampleRate: 0,
    replaysOnErrorSampleRate: 0,
    replaysSessionSampleRate: 0,
    sendClientReports: false,
    sendDefaultPii: false,
    tracesSampleRate: 0,
    beforeSend: (event, hint) => {
      if (hint) hint.attachments = []
      return scrubSentryEvent(event)
    },
    integrations: (integrations) =>
      integrations.filter((integration) => integration.name !== 'BrowserSession'),
  })
  Sentry.setUser({ id: getInstallationId() })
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
      } else if (hasTelemetryConsent()) {
        await window.vestryDesktop.setTelemetryPreferences({
          productAnalytics: preferences.productAnalytics,
          crashReports: preferences.crashReports,
          consentGranted: true,
        })
      } else {
        preferences = { ...defaults }
      }
      safeStorageSet(PREFERENCES_KEY, JSON.stringify(preferences))
    } catch {
      // Renderer-local preferences remain authoritative when IPC is unavailable.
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
  if (!preferences.productAnalytics) return
  if (!sentryInitialized) initializeSentry()
  if (!sentryInitialized) return
  const attributes = safeMetricAttributes(name, properties)
  Sentry.metrics.count('vestry.product.event', 1, { attributes })
  if (name.startsWith('chat_run_')) captureAiUsageMetrics(properties, attributes)
}

export function captureTelemetryError(error: unknown, errorCode: string): string | null {
  if (!preferences.crashReports || !sentryInitialized) return null
  return Sentry.captureException(error, { tags: { error_code: errorCode } })
}

export function getRecentTelemetryEvents(): RecentTelemetryEvent[] {
  return recentEvents.map((event) => ({ ...event }))
}

export function getLastSentryEventId(): string | null {
  if (!preferences.crashReports || !sentryInitialized) return null
  return Sentry.lastEventId() || null
}
