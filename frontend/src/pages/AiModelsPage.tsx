import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import { SETTINGS_MODEL_PROVIDERS, getModelById } from '@/pages/ChatPage/chatModelSelection'
import { customFetch } from '@/shared/api'
import { AiBrowserIcon } from '@hugeicons/core-free-icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

type ModelSlotApi = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm' | 'deepseek' | 'qwen' | 'typesafe'
  model: string
  enabled: boolean
  has_enable_flag: boolean
  title: string
  description: string
  group: string
  allowed_keys: string[]
  source: 'override' | 'settings' | 'catalog'
  mode?: string | null
}

type ModelPreferencesResponse = {
  version: number
  slots: ModelSlotApi[]
}

type DraftSlot = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm' | 'deepseek' | 'qwen' | 'typesafe'
  model: string
  modeId: string | null
  enabled: boolean
  hasEnableFlag: boolean
  title: string
  description: string
  group: string
}

const QUERY_KEY = ['agents', 'model-preferences'] as const

/** Map a stored provider/model (+ optional mode) onto a ChatInput mode id. */
export function modeIdForSlot(slot: Pick<ModelSlotApi, 'provider' | 'model' | 'mode'>): string {
  if (typeof slot.mode === 'string' && slot.mode.trim()) {
    const canonicalMode = slot.mode.trim()
    const resolved = getModelById(canonicalMode)
    if (
      resolved.id === canonicalMode &&
      resolved.provider === slot.provider &&
      resolved.providerModel === slot.model
    ) {
      return resolved.id
    }
  }
  throw new Error(`Model slot ${slot.provider}:${slot.model} is missing a matching runtime mode`)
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

/** Clear actor overrides so slots fall through to product catalog defaults. */
export async function resetModelPreferences(): Promise<ModelPreferencesResponse> {
  return customFetch<ModelPreferencesResponse>('/agents/model-preferences', {
    method: 'PUT',
    body: { slots: [] },
  })
}

export function hasPersistedOverrides(slots: Pick<ModelSlotApi, 'source'>[] | undefined): boolean {
  return (slots ?? []).some((slot) => slot.source === 'override')
}

function toDraft(slots: ModelSlotApi[]): DraftSlot[] {
  // Chat turns are selected in the chat composer, not on this settings page.
  return slots
    .filter((slot) => slot.slot !== 'chat_default')
    .map((slot) => {
      if (slot.provider === 'typesafe')
        return {
          slot: slot.slot,
          provider: slot.provider,
          model: slot.model,
          modeId: null,
          enabled: slot.enabled,
          hasEnableFlag: slot.has_enable_flag,
          title: slot.title,
          description: slot.description,
          group: slot.group,
        }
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
  const canReset =
    Boolean(query.data) && (changed || hasPersistedOverrides(query.data?.slots)) && !query.isLoading

  const applyResponse = (data: ModelPreferencesResponse) => {
    const next = toDraft(data.slots)
    setDraft(next)
    setSavedKey(draftKey(next))
    void queryClient.setQueryData(QUERY_KEY, data)
  }

  const mutation = useMutation({
    mutationFn: () => saveModelPreferences(draft),
    onSuccess: (data) => {
      applyResponse(data)
      toast.success('AI model preferences saved')
    },
    onError: (error) => {
      toast.error('Could not save AI model preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    },
  })

  const resetMutation = useMutation({
    mutationFn: resetModelPreferences,
    onSuccess: (data) => {
      applyResponse(data)
      toast.success('Reset to default AI models')
    },
    onError: (error) => {
      toast.error('Could not reset AI model preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    },
  })

  const busy = mutation.isPending || resetMutation.isPending || query.isLoading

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
            <div className={cn(GROUPED_FORM_SURFACE_CLASS, 'px-4 py-6 text-sm text-zinc-500')}>
              Loading model preferences…
            </div>
          ) : null}

          {query.isError ? (
            <div className={cn(GROUPED_FORM_SURFACE_CLASS, 'px-4 py-6 text-sm text-zinc-600')}>
              Could not load model preferences. Confirm the API is running and try again.
            </div>
          ) : null}

          {groups.map(({ group, slots }) => (
            <section key={group} className="space-y-3">
              <h2 className="text-sm font-medium text-zinc-500">{group}</h2>
              <div className={cn(GROUPED_FORM_SURFACE_CLASS, GROUPED_FORM_DIVIDER_CLASS)}>
                {slots.map((slot) => {
                  const disabled = slot.hasEnableFlag && !slot.enabled
                  return (
                    <div
                      key={slot.slot}
                      className="grid min-h-20 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8"
                    >
                      <div>
                        <SettingsRowTitle as="h3" description={slot.description}>
                          {slot.title}
                        </SettingsRowTitle>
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
                          {slot.provider === 'typesafe' ? (
                            <span className="text-sm text-zinc-600">TypeSafe Jev 1.13</span>
                          ) : (
                            <ChatModelEffortPicker
                              model={slot.modeId!}
                              providers={SETTINGS_MODEL_PROVIDERS}
                              ariaLabel={`Model for ${slot.title}`}
                              disabled={disabled}
                              className="max-w-[280px]"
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
                            />
                          )}
                        </div>
                      </div>
                    </div>
                  )
                })}
              </div>
            </section>
          ))}

          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={!canReset || busy}
              onClick={() => resetMutation.mutate()}
            >
              {resetMutation.isPending ? 'Resetting…' : 'Reset to default'}
            </Button>
            <Button
              type="button"
              size="sm"
              disabled={!changed || busy}
              onClick={() => mutation.mutate()}
            >
              {mutation.isPending ? 'Saving…' : 'Save changes'}
            </Button>
          </div>
        </div>
      </main>
    </div>
  )
}
