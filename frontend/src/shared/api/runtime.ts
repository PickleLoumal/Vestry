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

export function getAuthToken(): string {
  return getStorageItem('vestry_api_token') || DEV_TOKEN
}

export function getApiBaseUrl(): string {
  return (getStorageItem('vestry_api_url') || config.api.baseUrl).replace(/\/$/, '')
}
