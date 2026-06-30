/**
 * API Client
 *
 * Typed fetch wrapper for Vestry Brain API.
 */

import { getSupabaseAccessToken } from '@/lib/supabaseClient'
import { getApiBaseUrl, isLocalAppMode } from './runtime'

export interface ApiClientConfig {
  baseUrl: string
}

export class ApiClient {
  private config: ApiClientConfig

  constructor() {
    this.config = {
      baseUrl: getApiBaseUrl(),
    }
  }

  setToken(_token: string) {
    // Kept for older call sites; product auth now comes from Supabase Auth.
  }

  setBaseUrl(url: string) {
    this.config.baseUrl = url.replace(/\/$/, '')
    localStorage.setItem('vestry_api_url', this.config.baseUrl)
  }

  getConfig() {
    return { ...this.config }
  }

  private async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    const baseUrl = isLocalAppMode() ? getApiBaseUrl() : this.config.baseUrl
    const url = `${baseUrl}${endpoint}`
    const headers = new Headers(options.headers)
    const accessToken = isLocalAppMode() ? null : await getSupabaseAccessToken()

    if (!headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json')
    }
    if (accessToken && !headers.has('Authorization')) {
      headers.set('Authorization', `Bearer ${accessToken}`)
    }
    const method = String(options.method ?? 'GET').toUpperCase()
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method) && !headers.has('X-Vestry-User')) {
      headers.set('X-Vestry-User', '1')
    }

    const response = await fetch(url, {
      ...options,
      headers,
      credentials: options.credentials ?? (isLocalAppMode() ? 'include' : 'omit'),
    })

    if (!response.ok) {
      const error = await response.text()
      throw new Error(`API Error ${response.status}: ${error}`)
    }

    return response.json()
  }

  // Health
  async health() {
    return this.request<HealthResponse>('/health')
  }

  // Transactions
  async getTransactionsRaw(page = 1, limit = 50) {
    return this.request<TransactionsRawResponse>(`/transactions/raw?page=${page}&limit=${limit}`)
  }
}

// Types
export interface HealthResponse {
  status: string
  timestamp: string
  ledger_db_ok: boolean
}

export interface TransactionsRawResponse {
  data: unknown[]
  meta?: {
    pagination?: {
      total: number
      count: number
      per_page: number
      current_page: number
      total_pages: number
    }
  }
}

// Singleton instance
export const apiClient = new ApiClient()
