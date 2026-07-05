import { config } from '@/shared/config'

export type VestryRuntimeMode = 'server' | 'local_app'

const LOCAL_APP_DEFAULT_API_BASE_URL = import.meta.env.VITE_LOCAL_API_URL || 'http://127.0.0.1:8000'

function getStorageItem(key: string): string | null {
  if (typeof window === 'undefined') return null

  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function removeStorageItem(key: string): void {
  if (typeof window === 'undefined') return

  try {
    localStorage.removeItem(key)
  } catch {
    // Ignore unavailable storage.
  }
}

export function getRuntimeMode(): VestryRuntimeMode {
  return import.meta.env.VITE_VESTRY_RUNTIME_MODE === 'local_app' ? 'local_app' : 'server'
}

export function isLocalAppMode(): boolean {
  return getRuntimeMode() === 'local_app'
}

export function isLocalApiBaseUrl(value: string | null | undefined): boolean {
  if (!value) return true
  const normalized = value.trim()
  if (!normalized) return true
  if (normalized.startsWith('/') && !normalized.startsWith('//')) return true

  try {
    const fallbackOrigin =
      typeof window !== 'undefined' && window.location?.origin
        ? window.location.origin
        : 'http://localhost'
    const url = new URL(normalized, fallbackOrigin)
    return ['localhost', '127.0.0.1', '::1', '[::1]'].includes(url.hostname)
  } catch {
    return false
  }
}

function isCurrentPageLocal(): boolean {
  if (typeof window === 'undefined' || !window.location?.origin) return true
  return isLocalApiBaseUrl(window.location.origin)
}

function localAppFallbackApiBaseUrl(): string {
  return isCurrentPageLocal() ? '' : LOCAL_APP_DEFAULT_API_BASE_URL
}

export function getApiBaseUrl(): string {
  const stored = getStorageItem('vestry_api_url')
  if (isLocalAppMode()) {
    if (stored && !isLocalApiBaseUrl(stored)) {
      removeStorageItem('vestry_api_url')
    } else if (stored) {
      return stored.replace(/\/$/, '')
    }
    const configured = config.api.baseUrl.replace(/\/$/, '')
    if (!configured) return localAppFallbackApiBaseUrl()
    return isLocalApiBaseUrl(configured) ? configured : localAppFallbackApiBaseUrl()
  }
  return (stored || config.api.baseUrl).replace(/\/$/, '')
}
