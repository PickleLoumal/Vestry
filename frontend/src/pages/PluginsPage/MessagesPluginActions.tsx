import { SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import { Button } from '@/components/ui/Button'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Dialog, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { PluginActionsMenu } from './PluginActionsMenu'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'

const ROOT = '/plugins/messages'
type ApprovalMode = 'auto' | 'prompt' | 'writes' | 'approve'
type ReadPolicy = 'askPerChat' | 'allowUnconfiguredChats' | 'allowAllChats'
type ReadDecision = 'alwaysAllow' | 'ask' | 'alwaysDeny'
export type MessagesPreferences = {
  enabled: boolean
  default_tools_approval_mode: ApprovalMode
  tools: Record<string, { enabled: boolean; approval_mode?: ApprovalMode | null }>
  read_access_policy: ReadPolicy
  read_decisions: Record<string, ReadDecision>
  send_allow_all_chats: boolean
  send_approved_chats: string[]
}
type Connection = {
  available: boolean
  status: 'ready' | 'not_installed' | 'permission_required' | 'unsupported' | 'unavailable'
  detail: string | null
}
type Settings = {
  preferences: MessagesPreferences
  tools: Array<{ name: string; description: string; read_only: boolean }>
}
type Chat = { chat_guid: string; display_name: string }
const READ_POLICIES = [
  { value: 'askPerChat', label: 'Ask by default' },
  { value: 'allowUnconfiguredChats', label: 'Allow by default' },
  { value: 'allowAllChats', label: 'Allow all chats' },
]
const READ_DECISIONS = [
  { value: 'alwaysAllow', label: 'Always allow' },
  { value: 'ask', label: 'Always ask' },
  { value: 'alwaysDeny', label: 'Never allow' },
]
const GROUP = `${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`
const SELECTION = 'h-8 w-40 shrink-0 rounded-[9px] px-2.5'

function Actions({
  owner,
  compact,
  onTry,
}: { owner: string; compact: boolean; onTry: () => void }) {
  const client = useQueryClient()
  const [manage, setManage] = useState(false)
  const [adding, setAdding] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [chatNames, setChatNames] = useState<Record<string, string>>({})
  const key = ['messages', owner]
  const connection = useQuery({
    queryKey: [...key, 'connection'],
    queryFn: ({ signal }) => userClient.get<Connection>(ROOT, { signal }),
  })
  const settings = useQuery({
    queryKey: [...key, 'settings'],
    queryFn: ({ signal }) => userClient.get<Settings>(`${ROOT}/settings`, { signal }),
  })
  const permissions = useQuery({
    queryKey: [...key, 'permissions'],
    enabled: manage,
    queryFn: ({ signal }) => userClient.get<{ contacts: string; full_disk_access: boolean }>(`${ROOT}/permissions`, { signal }),
  })
  useEffect(() => window.vestryDesktop?.onMessagesAccessError?.(() => {
    setError('Could not open Messages permissions.')
  }), [])
  const contactsStatus = permissions.data?.contacts
  const diskAllowed = permissions.data?.full_disk_access === true
  useEffect(() => window.vestryDesktop?.onMessagesAccessGranted?.(() => {
    void client.invalidateQueries({ queryKey: ['messages', owner] })
  }), [client, owner])
  useEffect(() => {
    if (!manage) return
    const refresh = () => { void client.invalidateQueries({ queryKey: ['messages', owner] }) }
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [manage, client, owner])
  const preferences = settings.data?.preferences
  const ready = connection.data?.status === 'ready' && preferences?.enabled === true
  const chats = useQuery({
    queryKey: [...key, 'chats', search],
    enabled: manage && ready,
    queryFn: ({ signal }) =>
      userClient.get<{ chats: Chat[] }>(`${ROOT}/chats?query=${encodeURIComponent(search)}`, {
        signal,
      }),
    retry: false,
  })
  useEffect(() => {
    if (!chats.data) return
    setChatNames((known) => ({
      ...known,
      ...Object.fromEntries(chats.data.chats.map((chat) => [chat.chat_guid, chat.display_name])),
    }))
  }, [chats.data])
  const name = (guid: string) => chatNames[guid] || 'Conversation'
  async function perform(action: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      await action()
    } catch {
      setError('Could not update Messages.')
    } finally {
      setBusy(false)
    }
  }
  async function save(next: MessagesPreferences) {
    await perform(async () => {
      await userClient.put<MessagesPreferences>(`${ROOT}/settings`, next)
      await client.invalidateQueries({ queryKey: key })
    })
  }
  const canInstall = preferences != null && connection.data?.status !== 'unsupported'
  const openPrivacy = window.vestryDesktop?.openMessagesPrivacySettings
  const openContacts = window.vestryDesktop?.openMessagesContactsSettings
  return (
    <>
      <div className="flex items-center gap-2">
        <PluginActionsMenu
          name="Messages"
          compact={compact}
          actions={[
            { label: 'Permissions', onSelect: () => setManage(true) },
            {
              label: preferences?.enabled ? 'Disable plugin' : 'Install plugin',
              disabled: busy || !canInstall,
              onSelect: () => {
                if (preferences) void save({ ...preferences, enabled: !preferences.enabled })
              },
            },
          ]}
        />
        {!compact && (
          <Button
            size="sm"
            disabled={busy || !canInstall}
            onClick={(event) => {
              event.stopPropagation()
              if (ready) onTry()
              else {
                setManage(true)
                if (preferences && !preferences.enabled)
                  void save({ ...preferences, enabled: true })
              }
            }}
          >
            {ready ? 'Try now' : preferences?.enabled ? 'Set up Messages' : 'Install plugin'}
          </Button>
        )}
      </div>
      <Dialog open={manage} onOpenChange={setManage}>
        <VestryLightDialogContent
          className="max-h-[85vh] w-[min(92vw,560px)] grid-rows-[auto_minmax(0,1fr)]"
          showClose
        >
          <header className="px-5 pb-3 pt-5">
            <DialogTitle className="text-[14px] font-medium tracking-[-0.02em]">
              Messages
            </DialogTitle>
            <DialogDescription className="sr-only">Messages permissions</DialogDescription>
          </header>
          <div className="min-h-0 space-y-5 overflow-y-auto px-5 pb-5 text-sm">
            <div className={GROUP}>
              <SettingsRow>
                <SettingsRowTitle>Full Disk Access</SettingsRowTitle>
                <div className="flex items-center gap-2">
                  <Button variant="outline" aria-label={diskAllowed ? 'Full Disk Access allowed' : 'Allow Full Disk Access'} disabled={busy || !openPrivacy || connection.data?.status === 'unsupported'}
                    onClick={() => { if (openPrivacy) void perform(openPrivacy) }}>
                    {diskAllowed ? 'Allowed' : 'Allow'}
                  </Button>
                </div>
              </SettingsRow>
              <SettingsRow>
                <SettingsRowTitle>Contacts</SettingsRowTitle>
                <div className="flex items-center gap-2">
                  <Button variant="outline" aria-label={contactsStatus === 'granted' ? 'Contacts allowed' : 'Allow Contacts access'} disabled={busy || connection.data?.status === 'unsupported' || contactsStatus === 'restricted'}
                    onClick={() => void perform(async () => {
                      if ((contactsStatus === 'denied' || contactsStatus === 'granted') && openContacts) await openContacts()
                      else {
                        const result = await userClient.post<{ status: string }>(`${ROOT}/permissions/contacts`)
                        client.setQueryData([...key, 'permissions'], { ...permissions.data, contacts: result.status })
                        await client.invalidateQueries({ queryKey: [...key, 'chats'] })
                      }
                    })}>
                    {contactsStatus === 'granted' ? 'Allowed' : 'Allow'}
                  </Button>
                </div>
              </SettingsRow>
            </div>
            {settings.isLoading ? (
              <output>Loading…</output>
            ) : settings.isError ? (
              <div className="flex items-center justify-between gap-2" role="alert">
                Could not load settings.
                <Button variant="ghost" onClick={() => void settings.refetch()}>
                  Retry
                </Button>
              </div>
            ) : (
              preferences && (
                <>
                  <section className="space-y-2" aria-label="Read access">
                    <SettingsSectionTitle>Read access</SettingsSectionTitle>
                    <div className={GROUP}>
                      <SettingsRow>
                        <SettingsRowTitle>Reading behavior</SettingsRowTitle>
                        <VestrySelection
                          ariaLabel="Reading behavior"
                          triggerClassName={SELECTION}
                          options={READ_POLICIES}
                          value={preferences.read_access_policy}
                          disabled={busy}
                          onValueChange={(value) =>
                            void save({ ...preferences, read_access_policy: value as ReadPolicy })
                          }
                        />
                      </SettingsRow>
                      {preferences.read_access_policy !== 'allowAllChats' && (
                        <>
                          {Object.entries(preferences.read_decisions).map(([guid, decision]) => (
                            <SettingsRow key={guid}>
                              <SettingsRowTitle>{name(guid)}</SettingsRowTitle>
                              <div className="flex items-center gap-1">
                                <VestrySelection
                                  ariaLabel={`Read access for ${name(guid)}`}
                                  triggerClassName={SELECTION}
                                  options={READ_DECISIONS}
                                  value={decision}
                                  disabled={busy}
                                  onValueChange={(value) =>
                                    void save({
                                      ...preferences,
                                      read_decisions: {
                                        ...preferences.read_decisions,
                                        [guid]: value as ReadDecision,
                                      },
                                    })
                                  }
                                />
                                <Button
                                  variant="ghost"
                                  disabled={busy}
                                  aria-label={`Remove read permission for ${name(guid)}`}
                                  onClick={() => {
                                    const next = { ...preferences.read_decisions }
                                    delete next[guid]
                                    void save({ ...preferences, read_decisions: next })
                                  }}
                                >
                                  Remove
                                </Button>
                              </div>
                            </SettingsRow>
                          ))}
                          <div className="space-y-2 p-4">
                            {adding ? (
                              <>
                                <form
                                  className="flex items-center gap-2"
                                  onSubmit={(event) => {
                                    event.preventDefault()
                                    setSearch(query)
                                  }}
                                >
                                  <VestrySearchInput
                                    label="Find a conversation"
                                    containerClassName="min-w-0 flex-1"
                                    placeholder="Name or phone number"
                                    value={query}
                                    onChange={(event) => setQuery(event.target.value)}
                                  />
                                  <Button
                                    type="submit"
                                    variant="outline"
                                    disabled={!ready || chats.isFetching}
                                  >
                                    Find
                                  </Button>
                                  <Button
                                    type="button"
                                    variant="ghost"
                                    onClick={() => setAdding(false)}
                                  >
                                    Cancel
                                  </Button>
                                </form>
                                {chats.isError && (
                                  <span role="alert">Could not find conversations.</span>
                                )}
                                {chats.data?.chats
                                  .filter((chat) => !(chat.chat_guid in preferences.read_decisions))
                                  .map((chat) => (
                                    <div
                                      key={chat.chat_guid}
                                      className="flex items-center justify-between gap-3"
                                    >
                                      <span className="min-w-0 truncate">{chat.display_name}</span>
                                      <VestrySelection
                                        ariaLabel={`Set read permission for ${chat.display_name}`}
                                        placeholder="Set read access"
                                        triggerClassName={SELECTION}
                                        options={READ_DECISIONS}
                                        disabled={busy}
                                        onValueChange={(value) =>
                                          void save({
                                            ...preferences,
                                            read_decisions: {
                                              ...preferences.read_decisions,
                                              [chat.chat_guid]: value as ReadDecision,
                                            },
                                          })
                                        }
                                      />
                                    </div>
                                  ))}
                              </>
                            ) : (
                              <Button
                                variant="outline"
                                disabled={!ready}
                                onClick={() => setAdding(true)}
                              >
                                Add conversation
                              </Button>
                            )}
                          </div>
                        </>
                      )}
                    </div>
                  </section>
                  <section className="space-y-2" aria-label="Send access">
                    <SettingsSectionTitle>Send access</SettingsSectionTitle>
                    <div className={GROUP}>
                      <SettingsRow>
                        <SettingsRowTitle>Always allow sending</SettingsRowTitle>
                        <Switch
                          aria-label="Always allow sending to all chats"
                          checked={preferences.send_allow_all_chats}
                          disabled={busy}
                          onCheckedChange={(checked) =>
                            void save({ ...preferences, send_allow_all_chats: checked })
                          }
                        />
                      </SettingsRow>
                      {!preferences.send_allow_all_chats &&
                        preferences.send_approved_chats.map((guid) => (
                          <SettingsRow key={guid}>
                            <SettingsRowTitle>{name(guid)}</SettingsRowTitle>
                            <Button
                              variant="ghost"
                              disabled={busy}
                              aria-label={`Remove send permission for ${name(guid)}`}
                              onClick={() =>
                                void save({
                                  ...preferences,
                                  send_approved_chats: preferences.send_approved_chats.filter(
                                    (value) => value !== guid
                                  ),
                                })
                              }
                            >
                              Remove
                            </Button>
                          </SettingsRow>
                        ))}
                    </div>
                  </section>
                </>
              )
            )}
            {error && (
              <span role="alert" className="text-destructive">
                {error}
              </span>
            )}
          </div>
        </VestryLightDialogContent>
      </Dialog>
    </>
  )
}

export function MessagesPluginActions({
  compact = false,
  onTry,
}: { compact?: boolean; onTry: () => void }) {
  const { me } = useUserAuth()
  return me ? <Actions key={me.id} owner={String(me.id)} compact={compact} onTry={onTry} /> : null
}
