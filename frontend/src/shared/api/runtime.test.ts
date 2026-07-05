import { afterEach, describe, expect, it, vi } from 'vitest'
import { getApiBaseUrl } from './runtime'

describe('API runtime mode', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
  })

  it('uses the local backend fallback instead of same-origin on public local-app pages', () => {
    vi.stubEnv('VITE_VESTRY_RUNTIME_MODE', 'local_app')
    vi.stubGlobal('window', { location: { origin: 'https://vestry.example' } })
    vi.stubGlobal('localStorage', {
      getItem: vi.fn(() => null),
      removeItem: vi.fn(),
    })

    expect(getApiBaseUrl()).toBe('http://127.0.0.1:8000')
  })
})
