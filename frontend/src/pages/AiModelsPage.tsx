import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import {
  DEFAULT_CHAT_MODEL_ID,
  SETTINGS_MODEL_PROVIDERS,
  getModelById,
} from '@/pages/ChatPage/chatModelSelection'
import { customFetch } from '@/shared/api'
import { AiBrowserIcon } from '@hugeicons/core-free-icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

type ModelSlotApi = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm'
  model: string
  enabled: boolean
  has_enable_flag: boolean
  title: string
  description: string
  group: string
  allowed_keys: string[]
  mode?: string | null
}

type ModelPreferencesResponse = {
  version: number
  slots: ModelSlotApi[]
}

type DraftSlot = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm'
  model: string
  modeId: string
  enabled: boolean
  hasEnableFlag: boolean
  title: string
  description: string
  group: string
}

const QUERY_KEY = ['agents', 'model-preferences'] as const

/** Map a stored provider/model (+ optional mode) onto a ChatInput mode id. */
function modeIdForSlot(slot: Pick<ModelSlotApi, 'provider' | 'model' | 'mode'>): string {
  if (typeof slot.mode === 'string' && slot.mode.trim()) {
    const resolved = getModelById(slot.mode.trim())
    if (resolved.providerModel === slot.model || slot.provider === 'glm') {
      return resolved.id
    }
  }
  if (slot.provider === 'glm' && slot.model === 'glm-5.1') return 'glm-5.1'
  if (slot.provider === 'glm' && slot.model === 'glm-5.2') return DEFAULT_CHAT_MODEL_ID
  if (
    slot.provider === 'glm' &&
    (slot.model === 'glm-4.7-flash' || slot.model === 'glm-4.7-flashx')
  ) {
    return slot.model
  }
  // Legacy non-GLM bindings coerce onto the chat GLM ladder.
  return DEFAULT_CHAT_MODEL_ID
}

async function fetchModelPreferences(): Promise<ModelPreferencesResponse> {
  return customFetch<ModelPreferencesResponse>('/agents/model-preferences')
}

async function saveModelPreferences(slots: DraftSlot[]): Promise<ModelPreferencesResponse> {
  return customFetch<ModelPreferencesResponse>('/agents/model-preferences', {
    method: 'PUT',
    body: {
      slots: slots.map((slot) => ({
        slot: slot.slot,
        provider: slot.provider,
        model: slot.model,
        mode: slot.modeId,
        enabled: slot.hasEnableFlag ? slot.enabled : null,
      })),
    },
  })
}

function toDraft(slots: ModelSlotApi[]): DraftSlot[] {
  // Chat turns and the admin-only AI critic are not user settings. Keep the
  // client fail-closed if it is temporarily paired with an older API build.
  return slots
    .filter((slot) => slot.slot !== 'chat_default' && slot.slot !== 'ai_critic')
    .map((slot) => {
      const modeId = modeIdForSlot(slot)
      const selection = getModelById(modeId)
      return {
        slot: slot.slot,
        provider: selection.provider,
        model: selection.providerModel,
        modeId: selection.id,
        enabled: slot.enabled,
        hasEnableFlag: slot.has_enable_flag,
        title: slot.title,
        description: slot.description,
        group: slot.group,
      }
    })
}

function draftKey(slots: DraftSlot[]): string {
  return JSON.stringify(
    slots.map((slot) => ({
      slot: slot.slot,
      provider: slot.provider,
      model: slot.model,
      modeId: slot.modeId,
      enabled: slot.enabled,
    }))
  )
}

export function AiModelsPage() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: QUERY_KEY,
    queryFn: fetchModelPreferences,
  })
  const [draft, setDraft] = useState<DraftSlot[]>([])
  const [savedKey, setSavedKey] = useState('')

  useEffect(() => {
    if (!query.data) return
    const next = toDraft(query.data.slots)
    setDraft(next)
    setSavedKey(draftKey(next))
  }, [query.data])

  const groups = useMemo(() => {
    const order: string[] = []
    const byGroup = new Map<string, DraftSlot[]>()
    for (const slot of draft) {
      if (!byGroup.has(slot.group)) {
        order.push(slot.group)
        byGroup.set(slot.group, [])
      }
      byGroup.get(slot.group)?.push(slot)
    }
    return order.map((group) => ({ group, slots: byGroup.get(group) ?? [] }))
  }, [draft])

  const changed = draftKey(draft) !== savedKey

  const mutation = useMutation({
    mutationFn: () => saveModelPreferences(draft),
    onSuccess: (data) => {
      const next = toDraft(data.slots)
      setDraft(next)
      setSavedKey(draftKey(next))
      void queryClient.setQueryData(QUERY_KEY, data)
      toast.success('AI model preferences saved')
    },
    onError: (error) => {
      toast.error('Could not save AI model preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    },
  })

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-white font-sans text-zinc-900">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'AI models', icon: AiBrowserIcon }]} />

      <main className="min-h-0 flex-1 overflow-y-auto px-8 pb-10 pt-10 lg:px-16 lg:pt-12">
        <div className="mx-auto flex w-full max-w-4xl flex-col gap-6">
          <header className="mb-2">
            <h1 className="text-2xl font-medium tracking-[-0.03em]">AI models</h1>
            <p className="mt-2 text-sm leading-6 text-zinc-500">
              Choose which model powers each Vestry feature. Chat turns use the model picker in
              Chat. Provider keys stay on the AI providers page.
            </p>
          </header>

          {query.isLoading ? (
            <div className="rounded-[16px] border border-zinc-200 px-4 py-6 text-sm text-zinc-500">
              Loading model preferences…
            </div>
          ) : null}

          {query.isError ? (
            <div className="rounded-[16px] border border-zinc-200 px-4 py-6 text-sm text-zinc-600">
              Could not load model preferences. Confirm the API is running and try again.
            </div>
          ) : null}

          {groups.map(({ group, slots }) => (
            <section key={group} className="space-y-3">
              <h2 className="text-sm font-medium text-zinc-500">{group}</h2>
              <div className="divide-y divide-zinc-200 overflow-hidden rounded-[16px] border border-zinc-200">
                {slots.map((slot) => {
                  const disabled = slot.hasEnableFlag && !slot.enabled
                  return (
                    <div
                      key={slot.slot}
                      className="grid min-h-20 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8"
                    >
                      <div>
                        <SettingsRowTitle as="h3">{slot.title}</SettingsRowTitle>
                        <p className="mt-1 text-sm leading-6 text-zinc-500">{slot.description}</p>
                      </div>
                      <div className="flex flex-wrap items-center justify-end gap-3">
                        {slot.hasEnableFlag ? (
                          <Switch
                            checked={slot.enabled}
                            onCheckedChange={(enabled) =>
                              setDraft((current) =>
                                current.map((row) =>
                                  row.slot === slot.slot ? { ...row, enabled } : row
                                )
                              )
                            }
                            aria-label={`Enable ${slot.title}`}
                            className="h-[18px] w-8 focus-visible:ring-0 focus-visible:ring-offset-0 [&>span]:size-3.5 [&>span]:data-[state=checked]:translate-x-3.5"
                          />
                        ) : null}
                        <div className={cn(disabled && 'pointer-events-none opacity-40')}>
                          <ChatModelEffortPicker
                            model={slot.modeId}
                            providers={SETTINGS_MODEL_PROVIDERS}
                            ariaLabel={`Model for ${slot.title}`}
                            onModelChange={(modeId) => {
                              const selection = getModelById(modeId)
                              setDraft((current) =>
                                current.map((row) =>
                                  row.slot === slot.slot
                                    ? {
                                        ...row,
                                        modeId: selection.id,
                                        provider: selection.provider,
                                        model: selection.providerModel,
                                      }
                                    : row
                                )
                              )
                            }}
                            trigger={({ open, providerLabel, effortLabel, showEffortBadge }) => (
                              <button
                                type="button"
                                disabled={disabled}
                                aria-label={`Model for ${slot.title}: ${providerLabel}${
                                  showEffortBadge ? ` ${effortLabel}` : ''
                                }`}
                                className={cn(
                                  'group inline-flex h-8 max-w-[280px] items-center justify-end text-[12px] font-medium tracking-[-0.01em] text-zinc-700 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-40'
                                )}
                              >
                                <span
                                  className={cn(
                                    'flex h-6 min-w-0 max-w-full items-center gap-1.5 rounded-full px-2 transition-colors group-hover:bg-zinc-100',
                                    open && 'bg-zinc-100'
                                  )}
                                >
                                  <span className="min-w-0 truncate text-zinc-600">
                                    {providerLabel}
                                  </span>
                                  {showEffortBadge ? (
                                    <span className="shrink-0 font-normal text-zinc-400">
                                      {effortLabel}
                                    </span>
                                  ) : null}
                                  <ChevronDown
                                    size={12}
                                    strokeWidth={1.5}
                                    className={cn(
                                      'shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                                      open && 'rotate-180 opacity-100'
                                    )}
                                  />
                                </span>
                              </button>
                            )}
                          />
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          ))}
        </div>
      </main>

      <footer className="shrink-0 border-t border-zinc-200 bg-white px-8 py-3 lg:px-16">
        <div className="mx-auto flex w-full max-w-4xl items-center justify-end">
          <Button
            type="button"
            disabled={!changed || mutation.isPending || query.isLoading}
            onClick={() => mutation.mutate()}
          >
            {mutation.isPending ? 'Saving…' : 'Save changes'}
          </Button>
        </div>
      </footer>
    </div>
  )
}
