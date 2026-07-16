import { app } from 'electron'
import * as fs from 'node:fs'
import * as path from 'node:path'
import type { AppConfig } from './paths'

/**
 * License validation with offline grace.
 *
 * Policy (locked in planning):
 * - When online, silently re-validate against Supabase and cache a local
 *   entitlement with a timestamp.
 * - When offline, the cached entitlement keeps the app fully working for
 *   `graceDays` (default 14) after the last successful validation.
 * - Enforcement is config-gated (`license.enforce`); source builds and
 *   MVP binaries run with enforcement off and only report status.
 */

export type LicenseState = 'valid' | 'grace' | 'expired' | 'unconfigured'

export interface LicenseStatus {
  state: LicenseState
  enforced: boolean
  lastValidatedAt: string | null
  graceDays: number
  daysRemaining: number | null
  plan: string | null
}

interface EntitlementCache {
  lastValidatedAt: string
  plan: string
  userId?: string
}

const DEFAULT_GRACE_DAYS = 14

function supabasePublicKey(config: AppConfig): string | undefined {
  return config.supabasePublishableKey ?? config.supabaseAnonKey
}

function entitlementFile(): string {
  return path.join(app.getPath('userData'), 'entitlement.json')
}

function readCache(): EntitlementCache | null {
  try {
    const parsed = JSON.parse(fs.readFileSync(entitlementFile(), 'utf-8'))
    if (typeof parsed?.lastValidatedAt === 'string') return parsed as EntitlementCache
    return null
  } catch {
    return null
  }
}

function writeCache(cache: EntitlementCache): void {
  fs.mkdirSync(path.dirname(entitlementFile()), { recursive: true })
  fs.writeFileSync(entitlementFile(), JSON.stringify(cache, null, 2), { mode: 0o600 })
}

export function evaluateStatus(
  cache: EntitlementCache | null,
  config: AppConfig,
  now: Date = new Date()
): LicenseStatus {
  const enforced = config.license?.enforce === true
  const graceDays = config.license?.graceDays ?? DEFAULT_GRACE_DAYS

  if (!config.supabaseUrl || !supabasePublicKey(config)) {
    return {
      state: 'unconfigured',
      enforced: false,
      lastValidatedAt: cache?.lastValidatedAt ?? null,
      graceDays,
      daysRemaining: null,
      plan: cache?.plan ?? null,
    }
  }

  if (!cache) {
    return {
      state: 'expired',
      enforced,
      lastValidatedAt: null,
      graceDays,
      daysRemaining: 0,
      plan: null,
    }
  }

  const elapsedMs = now.getTime() - new Date(cache.lastValidatedAt).getTime()
  const elapsedDays = elapsedMs / (24 * 3600 * 1000)
  const daysRemaining = Math.max(0, Math.ceil(graceDays - elapsedDays))

  if (elapsedDays <= 1) {
    return {
      state: 'valid',
      enforced,
      lastValidatedAt: cache.lastValidatedAt,
      graceDays,
      daysRemaining,
      plan: cache.plan,
    }
  }
  if (elapsedDays <= graceDays) {
    return {
      state: 'grace',
      enforced,
      lastValidatedAt: cache.lastValidatedAt,
      graceDays,
      daysRemaining,
      plan: cache.plan,
    }
  }
  return {
    state: 'expired',
    enforced,
    lastValidatedAt: cache.lastValidatedAt,
    graceDays,
    daysRemaining: 0,
    plan: cache.plan,
  }
}

/**
 * Online validation against Supabase.
 *
 * Uses the anon-key `auth/v1/user` endpoint with the signed-in user's
 * access token when the renderer supplies one; a 200 refreshes the local
 * entitlement. Failures never throw — offline simply leaves the cache
 * untouched and grace logic takes over.
 */
export async function validateOnline(
  config: AppConfig,
  accessToken: string | null
): Promise<LicenseStatus> {
  const publicKey = supabasePublicKey(config)
  if (config.supabaseUrl && publicKey && accessToken) {
    try {
      const response = await fetch(`${config.supabaseUrl}/auth/v1/user`, {
        headers: {
          apikey: publicKey,
          Authorization: `Bearer ${accessToken}`,
        },
      })
      if (response.ok) {
        const body = (await response.json()) as { id?: string }
        writeCache({
          lastValidatedAt: new Date().toISOString(),
          plan: 'standard',
          userId: body.id,
        })
      }
    } catch {
      // Offline or Supabase unreachable — grace period applies.
    }
  }
  return evaluateStatus(readCache(), config)
}

export function currentStatus(config: AppConfig): LicenseStatus {
  return evaluateStatus(readCache(), config)
}
