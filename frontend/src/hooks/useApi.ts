import { getApiBaseUrl } from '@/shared/api/runtime'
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

export function useApi() {
  const [config, setConfig] = useState<ApiConfig>(() => ({
    url: getStorageItem('vestry_api_url', getApiBaseUrl()),
  }))

  const updateConfig = useCallback((newConfig: Partial<ApiConfig>) => {
    setConfig((prev) => {
      const updated = { ...prev, ...newConfig }
      if (newConfig.url) setStorageItem('vestry_api_url', newConfig.url)
      return updated
    })
  }, [])

  const healthCheck = useCallback(async (): Promise<HealthResponse> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/health`, {
      credentials: 'include',
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json()
  }, [config])

  const deepScan = useCallback(async (): Promise<QuantReport> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/quant/deepscan`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      credentials: 'include',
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
