import { type SupabaseClient, createClient } from '@supabase/supabase-js'

const supabaseUrl = import.meta.env.VITE_SUPABASE_URL as string | undefined
const supabasePublishableKey =
  (import.meta.env.VITE_SUPABASE_ANON_KEY as string | undefined) ||
  (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined)

// Keep the SDK's existing project-scoped persistence key. Local restoration
// reads only its account identity; the server still authenticates the cookie.
const authStorageKey = supabaseUrl
  ? `sb-${new URL(supabaseUrl).hostname.split('.')[0]}-auth-token`
  : undefined

export const supabase: SupabaseClient | null =
  supabaseUrl && supabasePublishableKey
    ? createClient(supabaseUrl, supabasePublishableKey, {
        auth: {
          storageKey: authStorageKey,
          persistSession: true,
          autoRefreshToken: true,
          detectSessionInUrl: true,
        },
      })
    : null

export function getSupabaseClient(): SupabaseClient {
  if (!supabase) {
    throw new Error('Supabase is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.')
  }
  return supabase
}

export async function getSupabaseAccessContext(): Promise<{
  accessToken: string | null
  userId: string | null
}> {
  if (!supabase)
    return { accessToken: import.meta.env.DEV ? 'vestry-dev-token' : null, userId: null }
  const { data, error } = await supabase.auth.getSession()
  return {
    accessToken: error ? null : (data.session?.access_token ?? null),
    userId: error ? null : (data.session?.user.id ?? null),
  }
}

export async function getSupabaseAccessToken(): Promise<string | null> {
  return (await getSupabaseAccessContext()).accessToken
}

/** An account-selection hint, never authentication or a bearer-token source. */
export function getSupabaseStoredUserId(): string | null {
  if (!supabase || !authStorageKey) return null
  try {
    const callback = new URLSearchParams(window.location.hash.slice(1))
    if (
      new URLSearchParams(window.location.search).has('code') ||
      callback.has('access_token') ||
      callback.has('error')
    )
      return null
    const stored = localStorage.getItem(authStorageKey)
    const id = stored ? JSON.parse(stored)?.user?.id : null
    return typeof id === 'string' && id.length > 0 ? id : null
  } catch {
    // Unsupported, unavailable or malformed persistence uses the SDK path.
    return null
  }
}
