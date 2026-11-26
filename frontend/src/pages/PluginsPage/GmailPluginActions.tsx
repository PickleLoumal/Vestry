import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import type {
  GmailConnectionStatus,
  GmailLoginResponse,
  GmailLoginStatus,
  GmailDisconnectResponse,
  GmailSettingsResponse,
  GmailPreferences,
} from '@/shared/api/generated/model'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'

const ROOT = '/plugins/gmail'
const MODES = [
  ['auto', 'Auto'],
  ['prompt', 'Ask every time'],
  ['writes', 'Ask for writes'],
  ['approve', 'Always allow'],
] as const
const PRIMARY =
  'no-drag inline-flex h-token-button-composer items-center justify-center gap-1.5 rounded-lg border border-token-border bg-token-foreground px-3 text-base leading-[18px] text-token-dropdown-background enabled:hover:bg-token-foreground/80 disabled:opacity-40'

function errorMessage(error: unknown): string {
  const code = typeof error === 'string' ? error : String(error)
  if (code.includes('consent_denied'))
    return 'Google did not grant Gmail access. Check the message in your browser for details.'
  if (code.includes('google_admin_policy'))
    return 'Your Google Workspace policy blocks Gmail access. Contact your Workspace administrator.'
  if (code.includes('authorization_expired'))
    return 'Vestry did not receive authorization. Check the Google sign-in page, then reconnect Gmail.'
  if (code.includes('permission_required'))
    return 'Grant Gmail access in Google to finish connecting.'
  if (code.includes('gmail_not_configured'))
    return 'Gmail sign-in is not available in this Vestry installation yet.'
  return 'Could not complete this request. Please try again.'
}

function Actions({
  owner,
  compact,
  onTry,
}: { owner: string; compact: boolean; onTry: () => void }) {
  const client = useQueryClient()
  const key = ['gmail', owner]
  const [login, setLogin] = useState<GmailLoginResponse | null>(null)
  const pending = useRef<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [manage, setManage] = useState(false)
  const connection = useQuery({
    queryKey: [...key, 'connection'],
    queryFn: ({ signal }) => userClient.get<GmailConnectionStatus>(ROOT, { signal }),
  })
  const connected = connection.data?.status === 'connected'
  const settings = useQuery({
    queryKey: [...key, 'settings'],
    enabled: manage && connected,
    queryFn: ({ signal }) => userClient.get<GmailSettingsResponse>(`${ROOT}/settings`, { signal }),
  })
  const polling = useQuery({
    queryKey: [...key, 'login', login?.id],
    enabled: Boolean(login),
    queryFn: ({ signal }) =>
      userClient.get<GmailLoginStatus>(`${ROOT}/login/${login?.id}`, { signal }),
    refetchInterval: (query) =>
      !query.state.data || query.state.data.status === 'pending' ? 1000 : false,
    retry: 1,
  })
  useEffect(() => {
    const result = polling.data
    if (!result || result.status === 'pending') return
    pending.current = null
    setLogin(null)
    if (result.status === 'failed') toast.error(errorMessage(result.error))
    if (result.status === 'completed') toast.success('Gmail connected')
    void client.invalidateQueries({ queryKey: ['gmail', owner] })
  }, [polling.data, client, owner])
  useEffect(
    () => () => {
      if (pending.current)
        void userClient.delete(`${ROOT}/login/${pending.current}`).catch(() => undefined)
    },
    []
  )

  async function perform(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    try {
      await action()
    } catch (cause) {
      toast.error(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }
  function connect() {
    void perform(async () => {
      const result = await userClient.post<GmailLoginResponse>(`${ROOT}/login`)
      pending.current = result.id
      setLogin(result)
      setManage(false)
      window.open(result.authorization_url, '_blank', 'noopener,noreferrer')
    })
  }
  function save(preferences: GmailPreferences) {
    void perform(async () => {
      await userClient.put(`${ROOT}/settings`, preferences)
      await client.invalidateQueries({ queryKey: [...key, 'settings'] })
    })
  }
  function cancel() {
    if (!login) return
    void perform(async () => {
      await userClient.delete(`${ROOT}/login/${login.id}`)
      pending.current = null
      setLogin(null)
    })
  }
  const preferences = settings.data?.preferences
  return (
    <>
      <div className="flex items-center gap-2">
        <button
          type="button"
          aria-label="Manage Gmail"
          className="no-drag inline-flex size-8 items-center justify-center rounded-lg text-token-text-tertiary hover:bg-token-list-hover-background"
          onClick={() => setManage(true)}
        >
          <svg aria-hidden="true" className="size-5" viewBox="0 0 20 20" fill="currentColor">
            <circle cx="4.5" cy="10" r="1.25" />
            <circle cx="10" cy="10" r="1.25" />
            <circle cx="15.5" cy="10" r="1.25" />
          </svg>
        </button>
        {!compact && (
          <button
            type="button"
            disabled={busy || Boolean(login)}
            onClick={connected ? onTry : connect}
            className={PRIMARY}
          >
            {!connected && !login && (
              <span aria-hidden="true" className="text-xl leading-none">
                ＋
              </span>
            )}
            {login
              ? 'Connecting…'
              : connected
                ? 'Try now'
                : connection.data?.status === 'reauth_required'
                  ? 'Reconnect plugin'
                  : 'Install plugin'}
          </button>
        )}
      </div>
      <Dialog
        open={Boolean(login)}
        onOpenChange={(open) => {
          if (!open) cancel()
        }}
      >
        <DialogContent>
          <DialogTitle>Connect Gmail</DialogTitle>
          <DialogDescription>
            Complete sign-in in your browser to connect Gmail to Vestry.
          </DialogDescription>
          {login && (
            <a
              href={login.authorization_url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sm underline"
            >
              Continue in browser
            </a>
          )}
          <Button variant="ghost" disabled={busy} onClick={cancel}>
            Cancel sign-in
          </Button>
          {polling.isError && (
            <p role="alert">
              Could not check sign-in.{' '}
              <button type="button" className="underline" onClick={() => void polling.refetch()}>
                Retry status
              </button>
            </p>
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={manage} onOpenChange={setManage}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogTitle>Gmail</DialogTitle>
          <DialogDescription>
            {connection.data?.email ?? 'Connect your Google account to use this plugin.'}
          </DialogDescription>
          {connection.isError && (
            <p role="alert">
              Could not load plugin status.{' '}
              <button type="button" className="underline" onClick={() => void connection.refetch()}>
                Retry
              </button>
            </p>
          )}
          {!connected && (
            <Button disabled={busy} onClick={connect}>
              {connection.data?.status === 'reauth_required'
                ? 'Reconnect plugin'
                : 'Install plugin'}
            </Button>
          )}
          {connected && (
            <Button
              onClick={() => {
                setManage(false)
                onTry()
              }}
            >
              Try now
            </Button>
          )}
          {preferences && (
            <div className="flex flex-col gap-4 text-sm">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={preferences.enabled}
                  disabled={busy}
                  onChange={(event) => save({ ...preferences, enabled: event.target.checked })}
                />
                Enable Gmail
              </label>
              <label className="flex items-center justify-between gap-3">
                Default approval
                <select
                  aria-label="Gmail default approval"
                  value={preferences.default_tools_approval_mode}
                  disabled={busy}
                  onChange={(event) =>
                    save({
                      ...preferences,
                      default_tools_approval_mode: event.target
                        .value as GmailPreferences['default_tools_approval_mode'],
                    })
                  }
                  className="rounded border border-border bg-background p-2"
                >
                  {MODES.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <p className="text-muted-foreground">
                Auto asks for actions that change existing mail or send content outside your
                mailbox.
              </p>
              {settings.data?.tools.map((tool) => {
                const preference = preferences.tools?.[tool.name] ?? {
                  enabled: true,
                  approval_mode: null,
                }
                return (
                  <div
                    key={tool.name}
                    className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3"
                  >
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={preference.enabled}
                        disabled={busy}
                        onChange={(event) =>
                          save({
                            ...preferences,
                            tools: {
                              ...preferences.tools,
                              [tool.name]: { ...preference, enabled: event.target.checked },
                            },
                          })
                        }
                      />
                      {tool.name.replaceAll('_', ' ')}
                    </label>
                    <select
                      aria-label={`${tool.name} approval`}
                      value={preference.approval_mode ?? ''}
                      disabled={busy}
                      onChange={(event) =>
                        save({
                          ...preferences,
                          tools: {
                            ...preferences.tools,
                            [tool.name]: {
                              ...preference,
                              approval_mode: (event.target.value ||
                                null) as typeof preference.approval_mode,
                            },
                          },
                        })
                      }
                      className="rounded border border-border bg-background p-2"
                    >
                      <option value="">Use default</option>
                      {MODES.map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                  </div>
                )
              })}
            </div>
          )}
          {settings.isError && (
            <p role="alert">
              Could not load permissions.{' '}
              <button type="button" onClick={() => void settings.refetch()}>
                Retry
              </button>
            </p>
          )}
          {connection.data?.email && (
            <Button
              variant="ghost"
              disabled={busy}
              onClick={() =>
                void perform(async () => {
                  const result = await userClient.delete<GmailDisconnectResponse>(ROOT)
                  client.removeQueries({ queryKey: [...key, 'settings'] })
                  await client.invalidateQueries({ queryKey: [...key, 'connection'] })
                  toast.success('Gmail disconnected', {
                    description: result.remote_revocation_confirmed
                      ? undefined
                      : 'Remove Vestry access in your Google account to finish revoking access.',
                  })
                  setManage(false)
                })
              }
            >
              Disconnect
            </Button>
          )}
          <a
            href="https://myaccount.google.com/connections"
            target="_blank"
            rel="noopener noreferrer"
            className="text-sm underline"
          >
            Manage Google access
          </a>
        </DialogContent>
      </Dialog>
    </>
  )
}

export function GmailPluginActions({
  compact = false,
  onTry,
}: { compact?: boolean; onTry: () => void }) {
  const { me } = useUserAuth()
  return me?.id ? <Actions key={me.id} owner={me.id} compact={compact} onTry={onTry} /> : null
}
