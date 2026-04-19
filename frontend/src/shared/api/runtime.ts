import { config } from '@/shared/config'

const DEV_TOKEN = 'vestry-dev-token'

function getStorageItem(key: string): string | null {
  if (typeof window === 'undefined') return null

  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

/**
 * Resolve the bearer token sent on every non-admin API call.
 *
 * Resolution order (first non-empty wins):
 *   1. `localStorage.vestry_api_token` — per-browser override; useful when
 *      one developer needs to impersonate a different deployment without
 *      touching env files.
 *   2. `import.meta.env.VITE_API_TOKEN` — baked at build time from
 *      `frontend/.env.local`. This is the canonical "configure once" path
 *      so the token matches `VESTRY_API_TOKEN` on the FastAPI side.
 *   3. `DEV_TOKEN` — only valid when the backend has no
 *      `VESTRY_API_TOKEN` set (dev mode accepts any string). With a real
 *      token configured, this fallback will produce 401s.
 */
export function getAuthToken(): string {
  const fromStorage = getStorageItem('vestry_api_token')
  if (fromStorage) return fromStorage
  const fromEnv = import.meta.env.VITE_API_TOKEN as string | undefined
  if (fromEnv) return fromEnv
  return DEV_TOKEN
}

export function getApiBaseUrl(): string {
  return (getStorageItem('vestry_api_url') || config.api.baseUrl).replace(/\/$/, '')
}
