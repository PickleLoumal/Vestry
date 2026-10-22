import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const createClient = vi.hoisted(() => vi.fn(() => ({ auth: {} })))
vi.mock('@supabase/supabase-js', () => ({ createClient }))

describe('persisted SDK identity for local-session restoration', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/')
    vi.resetModules()
    createClient.mockClear()
    vi.stubEnv('VITE_SUPABASE_URL', 'https://project.supabase.co')
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'publishable-test-key')
  })
  afterEach(() => {
    window.history.replaceState(null, '', '/')
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
  })

  it('reads the same project key as the SDK without requiring or exposing a token', async () => {
    const getItem = vi.fn(() => JSON.stringify({ user: { id: 'actor' }, expires_at: 1 }))
    vi.stubGlobal('localStorage', { getItem })
    const { getSupabaseStoredUserId } = await import('./supabaseClient')
    expect(getSupabaseStoredUserId()).toBe('actor')
    expect(getItem).toHaveBeenCalledWith('sb-project-auth-token')
    expect(createClient).toHaveBeenCalledWith(
      'https://project.supabase.co',
      'publishable-test-key',
      {
        auth: {
          storageKey: 'sb-project-auth-token',
          persistSession: true,
          autoRefreshToken: true,
          detectSessionInUrl: true,
        },
      }
    )
  })

  it.each([null, '{broken', '{}', '{"user":{"id":1}}', '{"user":{"id":""}}'])(
    'uses the SDK fallback for missing or unreadable identity: %s',
    async (raw) => {
      vi.stubGlobal('localStorage', { getItem: () => raw })
      const { getSupabaseStoredUserId } = await import('./supabaseClient')
      expect(getSupabaseStoredUserId()).toBeNull()
    }
  )

  it('uses the SDK fallback if browser persistence is unavailable', async () => {
    vi.stubGlobal('localStorage', {
      getItem: () => {
        throw new Error('unavailable')
      },
    })
    const { getSupabaseStoredUserId } = await import('./supabaseClient')
    expect(getSupabaseStoredUserId()).toBeNull()
  })
})

it.each(['/?code=incoming', '/#access_token=incoming', '/#error=access_denied'])(
  'lets the SDK resolve an incoming auth callback before local restoration: %s',
  async (url) => {
    vi.resetModules()
    vi.stubEnv('VITE_SUPABASE_URL', 'https://project.supabase.co')
    vi.stubEnv('VITE_SUPABASE_ANON_KEY', 'publishable-test-key')
    window.history.replaceState(null, '', url)
    vi.stubGlobal('localStorage', { getItem: () => JSON.stringify({ user: { id: 'old' } }) })
    try {
      const { getSupabaseStoredUserId } = await import('./supabaseClient')
      expect(getSupabaseStoredUserId()).toBeNull()
    } finally {
      window.history.replaceState(null, '', '/')
      vi.unstubAllEnvs()
      vi.unstubAllGlobals()
    }
  }
)
