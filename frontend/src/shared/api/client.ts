/**
 * API Client
 *
 * Typed fetch wrapper for Vestry Brain API.
 */

import { config } from '@/shared/config'

export interface ApiClientConfig {
  baseUrl: string
  token: string
}

export class ApiClient {
  private config: ApiClientConfig

  constructor() {
    this.config = {
      baseUrl: config.api.baseUrl,
      token: localStorage.getItem('vestry_api_token') || '',
    }
  }

  setToken(token: string) {
    this.config.token = token
    localStorage.setItem('vestry_api_token', token)
  }

  setBaseUrl(url: string) {
    this.config.baseUrl = url.replace(/\/$/, '')
    localStorage.setItem('vestry_api_url', this.config.baseUrl)
  }

  getConfig() {
    return { ...this.config }
  }

  private async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    const url = `${this.config.baseUrl}${endpoint}`

    const headers: HeadersInit = {
      'Content-Type': 'application/json',
      ...(this.config.token && { Authorization: `Bearer ${this.config.token}` }),
      ...options.headers,
    }

    const response = await fetch(url, {
      ...options,
      headers,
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

  // Beancount
  async getBeancountEntries(limit = 500, maxPages = 20, useCache = true) {
    return this.request<BeancountEntriesResponse>(
      `/beancount/entries?limit=${limit}&max_pages=${maxPages}&use_cache=${useCache}`
    )
  }

  async queryBeancount(query: string, limit = 500, maxPages = 20, useCache = true) {
    return this.request<BeancountQueryResponse>('/beancount/query', {
      method: 'POST',
      body: JSON.stringify({ query, limit, max_pages: maxPages, use_cache: useCache }),
    })
  }
}

// Types
export interface HealthResponse {
  status: string
  timestamp: string
  firefly_ok: boolean
  firefly_sample?: unknown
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

export interface BeancountEntriesResponse {
  generated_at: string
  transactions: number
  source: { limit: number; max_pages: number }
  beancount: string
}

export interface BeancountQueryResponse {
  headers: string[]
  rows: string[][]
  generated_at: string
  source: { limit: number; max_pages: number }
}

// Singleton instance
export const apiClient = new ApiClient()

