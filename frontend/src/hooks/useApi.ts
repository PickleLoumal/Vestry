import { useState, useCallback } from 'react'
import type { DeepScanResponse, HealthResponse } from '../types/quant'

interface ApiConfig {
  url: string
  token: string
}

export function useApi() {
  const [config, setConfig] = useState<ApiConfig>(() => ({
    url: localStorage.getItem('vestry_api_url') || 'http://localhost:8000',
    token: localStorage.getItem('vestry_api_token') || ''
  }))

  const updateConfig = useCallback((newConfig: Partial<ApiConfig>) => {
    setConfig(prev => {
      const updated = { ...prev, ...newConfig }
      if (newConfig.url) localStorage.setItem('vestry_api_url', newConfig.url)
      if (newConfig.token) localStorage.setItem('vestry_api_token', newConfig.token)
      return updated
    })
  }, [])

  const healthCheck = useCallback(async (): Promise<HealthResponse> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/health`, {
      headers: { 'Authorization': `Bearer ${config.token}` }
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json()
  }, [config])

  const deepScan = useCallback(async (): Promise<DeepScanResponse> => {
    const res = await fetch(`${config.url.replace(/\/$/, '')}/agents/deepscan`, {
      method: 'POST',
      headers: { 
        'Authorization': `Bearer ${config.token}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({})
    })
    if (!res.ok) throw new Error(`API Error ${res.status}`)
    return res.json()
  }, [config])

  return {
    config,
    updateConfig,
    healthCheck,
    deepScan
  }
}

