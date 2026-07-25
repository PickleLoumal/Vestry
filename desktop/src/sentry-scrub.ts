export interface DesktopTelemetryPreferences {
  productAnalytics: boolean
  crashReports: boolean
  consentGranted: boolean
}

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

const SAFE_CONTEXT_FIELDS: Record<string, ReadonlySet<string>> = {
  app: new Set(['app_build', 'app_identifier', 'app_name', 'app_version']),
  device: new Set(['arch', 'brand', 'family', 'model']),
  electron: new Set(['name', 'version']),
  os: new Set(['build', 'kernel_version', 'name', 'version']),
  runtime: new Set(['name', 'version']),
}
const SAFE_TAG_KEYS = new Set([
  'app_version',
  'architecture',
  'build_sha',
  'error_code',
  'exit_code',
  'platform',
  'reason',
  'stage',
])

function asRecord(value: unknown): Record<string, unknown> | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

export function normalizeTelemetryPreferences(value: unknown): DesktopTelemetryPreferences {
  const record = asRecord(value)
  const consentGranted = record?.consentGranted === true
  return {
    productAnalytics: consentGranted && record?.productAnalytics === true,
    crashReports: consentGranted && record?.crashReports === true,
    consentGranted,
  }
}

function scrubUrl(value: string): string {
  try {
    const url = new URL(value)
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

function scrubFileReference(value: unknown): string | undefined {
  if (typeof value !== 'string' || !value) return undefined
  if (/^https?:/i.test(value)) return scrubUrl(value)
  if (/^(node:|webpack:|app:)/i.test(value) && !value.includes('/Users/')) return value
  const basename = value.replaceAll('\\', '/').split('/').filter(Boolean).at(-1)
  return basename ? `app:///${basename}` : undefined
}

function scrubStacktrace(value: unknown): Record<string, unknown> | undefined {
  const stacktrace = asRecord(value)
  if (!stacktrace || !Array.isArray(stacktrace.frames)) return undefined
  return {
    frames: stacktrace.frames.flatMap((candidate) => {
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
  const safe = Object.entries(SAFE_CONTEXT_FIELDS).flatMap(([name, fields]) => {
    const context = pickSafeRecord(contexts[name], fields)
    return context ? [[name, context] as const] : []
  })
  return safe.length ? Object.fromEntries(safe) : undefined
}

export function scrubSentryEvent(event: Record<string, unknown>): Record<string, unknown> {
  const user = asRecord(event.user)
  event.user = user && typeof user.id === 'string' ? { id: user.id } : undefined

  const request = asRecord(event.request)
  event.request =
    request && typeof request.url === 'string' ? { url: scrubUrl(request.url) } : undefined

  event.breadcrumbs = Array.isArray(event.breadcrumbs)
    ? event.breadcrumbs.flatMap((candidate) => {
        const breadcrumb = asRecord(candidate)
        if (!breadcrumb) return []
        return [
          Object.fromEntries(
            ['category', 'level', 'timestamp']
              .filter((key) => breadcrumb[key] !== undefined)
              .map((key) => [key, breadcrumb[key]])
          ),
        ]
      })
    : undefined

  event.contexts = scrubContexts(event.contexts)
  event.tags = pickSafeRecord(event.tags, SAFE_TAG_KEYS)

  const exception = asRecord(event.exception)
  event.exception =
    exception && Array.isArray(exception.values)
      ? {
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
      : undefined

  if (event.message) event.message = 'Application error'
  delete event.extra
  delete event.fingerprint
  delete event.logentry
  delete event.logger
  delete event.modules
  delete event.server_name
  delete event.threads
  delete event.transaction
  return event
}
