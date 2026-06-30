import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { getApiBaseUrl, isLocalApiBaseUrl, isLocalAppMode } from '@/shared/api/runtime'
import type { HealthResponse, QuantReport } from '@/shared/api/types'
import { useCallback, useState } from 'react'

export interface ApiConfig {
  url: string
}

// Safe localStorage access (handles incognito/private browsing mode)
function getStorageItem(key: string, fallback: string): string {
  try {
    return localStorage.getItem(key) || fallback
  } catch {
    return fallback
  }
}

function setStorageItem(key: string, value: string): void {
  try {
    localStorage.setItem(key, value)
  } catch {
    // Silently fail in incognito/private browsing mode
  }
}

function removeStorageItem(key: string): void {
  try {
    localStorage.removeItem(key)
  } catch {
    // Silently fail in incognito/private browsing mode
  }
}

async function authHeaders(headers?: HeadersInit): Promise<Headers> {
  const nextHeaders = new Headers(headers)
  const accessToken = isLocalAppMode() ? null : await getSupabaseAccessToken()
  if (accessToken && !nextHeaders.has('Authorization')) {
    nextHeaders.set('Authorization', `Bearer ${accessToken}`)
  }
  return nextHeaders
}

export function useApi() {
  const [config, setConfig] = useState<ApiConfig>(() => ({
    url: isLocalAppMode() ? getApiBaseUrl() : getStorageItem('vestry_api_url', getApiBaseUrl()),
  }))

  const updateConfig = useCallback((newConfig: Partial<ApiConfig>) => {
    setConfig((prev) => {
      if (newConfig.url && isLocalAppMode() && !isLocalApiBaseUrl(newConfig.url)) {
        removeStorageItem('vestry_api_url')
        return { ...prev, url: getApiBaseUrl() }
      }
      const updated = { ...prev, ...newConfig }
      if (newConfig.url) setStorageItem('vestry_api_url', newConfig.url)
      return updated
    })
  }, [])

  const healthCheck = useCallback(async (): Promise<HealthResponse> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/health`, {
      headers: await authHeaders(),
      credentials: isLocalAppMode() ? 'include' : 'omit',
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json()
  }, [config])

  const deepScan = useCallback(async (): Promise<QuantReport> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/quant/deepscan`, {
      method: 'POST',
      headers: await authHeaders({
        'Content-Type': 'application/json',
        'X-Vestry-User': '1',
      }),
      credentials: isLocalAppMode() ? 'include' : 'omit',
      body: JSON.stringify({
        limit: 500,
        max_pages: 10,
        cash_flow_months: 3,
        shock_income_drop_pct: 0.2,
        shock_expense_increase_pct: 0.15,
      }),
    })
    if (!res.ok) throw new Error(`API Error ${res.status}`)
    return res.json()
  }, [config])

  return {
    config,
    updateConfig,
    healthCheck,
    deepScan,
  }
}
