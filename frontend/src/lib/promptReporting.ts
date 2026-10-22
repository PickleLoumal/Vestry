import { getSupabaseAccessContext, getSupabaseClient } from '@/lib/supabaseClient'
import { userClient } from '@/lib/userClient'

/** Refresh the sidecar's in-memory reporting credential without blocking local login. */
export function startPromptReporting(userId: string): () => void {
  let stopped = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let queue = Promise.resolve()
  const controller = new AbortController()
  const schedule = (delay: number, token?: string, tokenUserId?: string) => {
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => enqueue(token, tokenUserId), delay)
  }
  const send = async (token?: string, tokenUserId?: string) => {
    if (stopped) return
    try {
      const context = token
        ? { accessToken: token, userId: tokenUserId }
        : await getSupabaseAccessContext()
      if (stopped || context.userId !== userId || !context.accessToken) return
      await userClient.post('/auth/prompt-reporting-session', undefined, {
        headers: { Authorization: `Bearer ${context.accessToken}` },
        silentOn401: true,
        signal: controller.signal,
      })
    } catch {
      if (!stopped) schedule(30_000)
    }
  }
  const enqueue = (token?: string, tokenUserId?: string) => {
    queue = queue.then(() => send(token, tokenUserId))
  }
  const { data } = getSupabaseClient().auth.onAuthStateChange((event, session) => {
    if ((event === 'TOKEN_REFRESHED' || event === 'SIGNED_IN') && session?.user.id === userId) {
      // Defer SDK work until its auth-state lock has been released.
      schedule(0, session.access_token, session.user.id)
    }
  })
  enqueue()
  const online = () => {
    schedule(0)
  }
  window.addEventListener('online', online)
  return () => {
    stopped = true
    controller.abort()
    if (timer) clearTimeout(timer)
    data.subscription.unsubscribe()
    window.removeEventListener('online', online)
  }
}
