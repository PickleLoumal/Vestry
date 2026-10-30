import openaiIconUrl from '@/assets/icons/openai.svg'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import { getGetProviderCredentialStatusProviderCredentialsGetQueryKey } from '@/shared/api/generated/endpoints/provider-credentials/provider-credentials'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import {
  CHATGPT_USAGE_URL,
  type ChatGPTProfile,
  chatGPTErrorMessage,
  useChatGPTConnection,
} from './useChatGPTConnection'

import type {
  ChatGPTLoginResponse as Login,
  ChatGPTLoginStatus as LoginState,
} from '@/shared/api/generated/model'

function Connection({ owner }: { owner: string }) {
  const queryClient = useQueryClient()
  const connection = useChatGPTConnection()
  const [login, setLogin] = useState<Login | null>(null)
  const pendingId = useRef<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [welcome, setWelcome] = useState(false)
  const welcomeKey = `vestry:chatgpt-plan-welcome:${owner}`
  const sharing = connection.data?.profiles.some((profile) => profile.sharing) === true

  useEffect(() => {
    if (!sharing) return
    try {
      setWelcome(localStorage.getItem(welcomeKey) !== 'seen')
    } catch {
      setWelcome(true)
    }
  }, [sharing, welcomeKey])

  function dismissWelcome() {
    setWelcome(false)
    // This flag is a UI preference; credentials and authorization URLs never
    // enter browser storage. Include the Vestry owner to isolate shared devices.
    try {
      localStorage.setItem(welcomeKey, 'seen')
    } catch {
      /* Storage disabled. */
    }
  }
  const polling = useQuery({
    queryKey: ['chatgpt', owner, 'login', login?.id],
    enabled: Boolean(login),
    queryFn: ({ signal }) => userClient.get<LoginState>(`/chatgpt/login/${login?.id}`, { signal }),
    refetchInterval: (query) =>
      query.state.data?.status === 'pending' || !query.state.data ? 1000 : false,
    retry: 1,
  })

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['chatgpt', owner] }),
      queryClient.invalidateQueries({
        queryKey: getGetProviderCredentialStatusProviderCredentialsGetQueryKey(),
      }),
    ])
  }

  useEffect(() => {
    const result = polling.data
    if (!result || result.status === 'pending') return
    pendingId.current = null
    setLogin(null)
    if (result.status === 'failed') setError(chatGPTErrorMessage(result.error))
    if (result.status === 'completed') setNotice('ChatGPT account connected.')
    void queryClient.invalidateQueries({ queryKey: ['chatgpt', owner] })
    void queryClient.invalidateQueries({
      queryKey: getGetProviderCredentialStatusProviderCredentialsGetQueryKey(),
    })
  }, [polling.data, owner, queryClient])

  useEffect(
    () => () => {
      if (pendingId.current)
        void userClient.delete(`/chatgpt/login/${pendingId.current}`).catch(() => undefined)
    },
    []
  )

  async function perform(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    setNotice(null)
    try {
      await action()
    } catch (cause) {
      setError(chatGPTErrorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  function signIn(profile?: ChatGPTProfile) {
    void perform(async () => {
      const result = await userClient.post<Login>('/chatgpt/login', {
        profile_id: profile?.id ?? null,
        reconsent: profile?.status === 'connected' && !profile.sharing,
      })
      pendingId.current = result.id
      setLogin(result)
    })
  }

  const data = connection.data
  return (
    <section
      id="settings-chatgpt"
      aria-label="ChatGPT account"
      className="mt-8 flex flex-col gap-4 border-t border-border pt-6"
    >
      <div className="flex items-center gap-2">
        <img src={openaiIconUrl} alt="" width={24} height={24} className="dark:invert" />
        <h2 className="text-sm font-medium">ChatGPT account</h2>
      </div>
      <p className="text-sm text-muted-foreground">
        Use your ChatGPT plan in Vestry. Subscription limits apply. OpenAI API keys use separate API
        billing.
      </p>
      {connection.isPending && (
        <output className="text-sm text-muted-foreground">Loading ChatGPT accounts…</output>
      )}
      {connection.isError && (
        <div role="alert" className="text-sm">
          <p>{chatGPTErrorMessage(connection.error)}</p>
          <Button variant="ghost" size="sm" onClick={() => void connection.refetch()}>
            Retry
          </Button>
        </div>
      )}
      {data && !data.available && (
        <p className="text-sm text-muted-foreground">
          Connect your ChatGPT account in the Vestry desktop app.
        </p>
      )}
      {data?.available && (
        <>
          {data.profiles.map((profile) => (
            <div key={profile.id} className="flex flex-wrap items-center justify-between gap-3">
              <div className="min-w-0 text-sm">
                <p className="truncate">
                  {profile.label}
                  {data.active_profile_id === profile.id ? ' · Active' : ''}
                </p>
                {profile.email && profile.email !== profile.label && (
                  <p className="truncate text-muted-foreground">{profile.email}</p>
                )}
                <p className="text-muted-foreground">
                  {profile.sharing
                    ? 'ChatGPT plan usage enabled'
                    : profile.status === 'connected'
                      ? 'Signed in · plan usage not authorized'
                      : profile.status === 'pending'
                        ? 'Sign-in needs to be completed'
                        : profile.status === 'reauth_required'
                          ? 'Reconnect to continue'
                          : 'Disconnected'}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                {(profile.verification_pending ||
                  (profile.sharing && data.active_profile_id !== profile.id)) && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy || Boolean(login)}
                    onClick={() =>
                      void perform(async () => {
                        await userClient.put(`/chatgpt/accounts/${profile.id}/active`)
                        await refresh()
                      })
                    }
                  >
                    {profile.verification_pending ? 'Verify connection' : 'Use account'}
                  </Button>
                )}
                {!profile.sharing && !profile.verification_pending && (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy || Boolean(login)}
                    onClick={() => signIn(profile)}
                  >
                    {profile.status === 'connected' ? 'Allow plan usage' : 'Reconnect'}
                  </Button>
                )}
                {profile.status !== 'disconnected' && (
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy || Boolean(login)}
                    onClick={() =>
                      void perform(async () => {
                        const result = await userClient.delete<{
                          remote_revocation_confirmed: boolean
                        }>(`/chatgpt/accounts/${profile.id}`)
                        setNotice(
                          result.remote_revocation_confirmed
                            ? 'ChatGPT account disconnected.'
                            : 'Disconnected locally. Revocation could not be confirmed; remove Vestry in ChatGPT settings to revoke the connection there.'
                        )
                        await refresh()
                      })
                    }
                  >
                    Disconnect
                  </Button>
                )}
              </div>
            </div>
          ))}
          {login ? (
            <div className="flex flex-col items-start gap-2">
              <Button asChild size="sm">
                <a href={login.authorization_url} target="_blank" rel="noopener noreferrer">
                  Continue in browser
                </a>
              </Button>
              <output className="text-sm text-muted-foreground">
                Finish signing in with ChatGPT, then return here. This link expires in 10 minutes.
              </output>
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                onClick={() =>
                  void perform(async () => {
                    await userClient.delete(`/chatgpt/login/${login.id}`)
                    pendingId.current = null
                    setLogin(null)
                    await refresh()
                  })
                }
              >
                Cancel sign-in
              </Button>
              {polling.isError && (
                <p role="alert" className="text-sm">
                  Could not check sign-in status.{' '}
                  <button
                    type="button"
                    className="underline"
                    onClick={() => void polling.refetch()}
                  >
                    Retry
                  </button>
                </p>
              )}
            </div>
          ) : (
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              disabled={busy}
              onClick={() => signIn()}
            >
              {busy
                ? 'Connecting…'
                : data.profiles.length
                  ? 'Add ChatGPT account'
                  : 'Continue with ChatGPT'}
            </Button>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {notice && <output className="text-sm text-muted-foreground">{notice}</output>}
      <a
        href={CHATGPT_USAGE_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="self-start text-sm text-muted-foreground underline underline-offset-4"
      >
        Manage ChatGPT usage
      </a>
      <Dialog
        open={welcome}
        onOpenChange={(open) => {
          if (!open) dismissWelcome()
        }}
      >
        <DialogContent>
          <DialogTitle>You’re using your ChatGPT plan</DialogTitle>
          <DialogDescription>
            Eligible requests made with a ChatGPT model use your ChatGPT plan. You can review usage
            and adjust limits in ChatGPT settings. OpenAI API keys use separate API billing.
          </DialogDescription>
          <a
            href={CHATGPT_USAGE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm underline"
          >
            Manage usage
          </a>
          <Button onClick={dismissWelcome}>Got it</Button>
        </DialogContent>
      </Dialog>
    </section>
  )
}

export function ChatGPTConnectionCard() {
  const { me } = useUserAuth()
  return me?.id ? <Connection key={me.id} owner={me.id} /> : null
}
