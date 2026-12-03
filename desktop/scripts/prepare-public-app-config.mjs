import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const PUBLIC_POLICY = Object.freeze({
  privacy: {
    supabaseRegion: 'United States (AWS us-west-2)',
    supabaseRetention: 'Account lifetime plus the published deletion window',
    sentryRetention: '30 days',
    privacyNoticeUrl: 'https://vestry-gamma.vercel.app/privacy',
    privacyRequestUrl: 'https://vestry-gamma.vercel.app/privacy-request',
  },
  license: {
    enforce: false,
    graceDays: 14,
  },
  updates: {
    enabled: true,
    checkIntervalMinutes: 60,
  },
})

function requiredValue(environment, name) {
  const value = environment[name]
  if (typeof value !== 'string' || !value.trim()) {
    throw new Error(`${name} is required`)
  }
  const trimmed = value.trim()
  if (/[\u0000-\u001f\u007f]/u.test(trimmed)) {
    throw new Error(`${name} must not contain control characters`)
  }
  return trimmed
}

function requireHttpsUrl(value, label) {
  let parsed
  try {
    parsed = new URL(value)
  } catch {
    throw new Error(`${label} must be a valid URL`)
  }
  if (parsed.protocol !== 'https:') throw new Error(`${label} must use HTTPS`)
  if (parsed.hostname === 'example' || parsed.hostname.endsWith('.example')) {
    throw new Error(`${label} must not use a placeholder domain`)
  }
  return parsed
}

function requireDeSentryDsn(value, label) {
  const parsed = requireHttpsUrl(value, label)
  if (!parsed.hostname.endsWith('.ingest.de.sentry.io')) {
    throw new Error(`${label} must use Sentry's DE ingestion region`)
  }
  if (!parsed.username || parsed.password || parsed.search || parsed.hash || !/^\/\d+\/?$/.test(parsed.pathname)) {
    throw new Error(`${label} requires a public key and numeric project ID`)
  }
  return parsed
}

export function buildPublicAppConfig(environment) {
  const releaseChannel = requiredValue(environment, 'RELEASE_CHANNEL')
  if (releaseChannel !== 'beta' && releaseChannel !== 'stable') {
    throw new Error('RELEASE_CHANNEL must be beta or stable')
  }

  const supabaseUrl = requiredValue(environment, 'VITE_SUPABASE_URL')
  const supabasePublishableKey = requiredValue(
    environment,
    'VITE_SUPABASE_PUBLISHABLE_KEY'
  )
  const rendererDsn = requiredValue(environment, 'VITE_SENTRY_DSN')
  const desktopDsn = requiredValue(environment, 'SENTRY_DESKTOP_DSN')
  const sidecarDsn = requiredValue(environment, 'SENTRY_SIDECAR_DSN')
  const promptBundleUrl = requiredValue(environment, 'VESTRY_PROMPT_BUNDLE_URL')
  const promptUrl = requireHttpsUrl(promptBundleUrl, 'Prompt distribution URL')
  if (promptUrl.username || promptUrl.password || promptUrl.search || promptUrl.hash ||
      !promptUrl.pathname.endsWith('/runtime/prompts')) {
    throw new Error('Prompt distribution URL must be a credential-free /runtime/prompts endpoint')
  }

  const inferenceGatewayUrl = requiredValue(environment, 'VESTRY_INFERENCE_GATEWAY_URL')
  const inferenceUrl = requireHttpsUrl(inferenceGatewayUrl, 'AI service URL')
  if (inferenceUrl.username || inferenceUrl.password || inferenceUrl.search || inferenceUrl.hash) {
    throw new Error('AI service URL must be credential-free')
  }

  requireHttpsUrl(supabaseUrl, 'Desktop Supabase URL')
  const sentryDsns = [
    requireDeSentryDsn(rendererDsn, 'Renderer Sentry DSN'),
    requireDeSentryDsn(desktopDsn, 'Desktop Sentry DSN'),
    requireDeSentryDsn(sidecarDsn, 'Sidecar Sentry DSN'),
  ]
  if (new Set(sentryDsns.map(dsn => dsn.hostname)).size !== 1) {
    throw new Error('Sentry DSNs must share one DE ingestion host')
  }
  if (new Set(sentryDsns.map(dsn => BigInt(dsn.pathname.split('/')[1]))).size !== sentryDsns.length) {
    throw new Error('Renderer, desktop and sidecar require distinct Sentry project IDs')
  }

  return {
    supabaseUrl,
    supabasePublishableKey,
    prompts: { bundleUrl: promptBundleUrl, label: 'production' },
    inference: { gatewayUrl: inferenceGatewayUrl },
    // Google Desktop OAuth clients are public clients. No user tokens belong here.
    ...(environment.VESTRY_GMAIL_OAUTH_CLIENT_ID ? { gmail: {
      clientId: environment.VESTRY_GMAIL_OAUTH_CLIENT_ID,
      clientSecret: environment.VESTRY_GMAIL_OAUTH_CLIENT_SECRET || undefined,
    } } : {}),
    sentry: {
      enabled: true,
      desktopDsn,
      sidecarDsn,
      environment: releaseChannel === 'stable' ? 'production' : 'beta',
    },
    privacy: { ...PUBLIC_POLICY.privacy },
    license: { ...PUBLIC_POLICY.license },
    updates: {
      ...PUBLIC_POLICY.updates,
      channel: releaseChannel,
    },
  }
}

export function writePublicAppConfig(outputFile, environment) {
  const config = buildPublicAppConfig(environment)
  fs.mkdirSync(path.dirname(outputFile), { recursive: true })
  fs.writeFileSync(outputFile, `${JSON.stringify(config, null, 2)}\n`, {
    mode: 0o600,
  })
  fs.chmodSync(outputFile, 0o600)
  return config
}

const isCli = process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])
if (isCli) {
  const outputFile = process.argv[2]
  if (!outputFile) throw new Error('Output file path is required')
  writePublicAppConfig(path.resolve(outputFile), process.env)
}
