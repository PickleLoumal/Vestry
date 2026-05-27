import { config } from '@/shared/config'

function getStorageItem(key: string): string | null {
  if (typeof window === 'undefined') return null

  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

export function getApiBaseUrl(): string {
  return (getStorageItem('vestry_api_url') || config.api.baseUrl).replace(/\/$/, '')
}
