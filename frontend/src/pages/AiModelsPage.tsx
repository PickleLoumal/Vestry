import { useNavigationState } from '@/components/layout/NavigationState'
import { SETTINGS_PAGES } from '@/components/layout/settingsNavigation'
import { ChatModelSettings } from '@/components/settings/ChatModelSettings'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import {
  MODEL_PREFERENCES_QUERY_KEY,
  type ModelPreferencesResponse,
  type ModelSlotApi,
  fetchModelPreferences,
  isModelSettingsSlot,
} from '@/components/settings/modelPreferences'
import { Button } from '@/components/ui/Button'
import {
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { toastIcons } from '@/components/ui/toast-icons'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import { SETTINGS_MODEL_PROVIDERS, getModelById } from '@/pages/ChatPage/chatModelSelection'
import { customFetch } from '@/shared/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'
import { toast } from 'sonner'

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

const QUERY_KEY = MODEL_PREFERENCES_QUERY_KEY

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

async function saveModelPreferences(slots: DraftSlot[]): Promise<ModelPreferencesResponse> {
  return customFetch<ModelPreferencesResponse>('/agents/model-preferences', {
    method: 'PUT',
    body: {
      scope: slots.map((slot) => slot.slot),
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
export async function resetModelPreferences(scope: string[]): Promise<ModelPreferencesResponse> {
  return customFetch<ModelPreferencesResponse>('/agents/model-preferences', {
    method: 'PUT',
    body: { slots: [], scope },
  })
}

export function hasPersistedOverrides(slots: Pick<ModelSlotApi, 'source'>[] | undefined): boolean {
  return (slots ?? []).some((slot) => slot.source === 'override')
}

function toDraft(slots: ModelSlotApi[]): DraftSlot[] {
  // Background-task slots are saved separately from the new-chat preferences.
  return slots.filter(isModelSettingsSlot).map((slot) => {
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
  const [draft, setDraft] = useNavigationState<DraftSlot[]>('models:draft', () =>
    query.data ? toDraft(query.data.slots) : []
  )
  const [savedKey, setSavedKey] = useNavigationState('models:savedKey', () =>
    query.data ? draftKey(toDraft(query.data.slots)) : draftKey([])
  )

  useEffect(() => {
    if (!query.data || draftKey(draft) !== savedKey) return
    const next = toDraft(query.data.slots)
    if (draftKey(next) === savedKey) return
    setDraft(next)
    setSavedKey(draftKey(next))
  }, [query.data, draft, savedKey, setDraft, setSavedKey])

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
    Boolean(query.data) &&
    (changed || hasPersistedOverrides(query.data?.slots.filter(isModelSettingsSlot))) &&
    !query.isLoading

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
      toast.success('AI model preferences saved', { icon: toastIcons.save })
    },
    onError: (error) => {
      toast.error('Could not save AI model preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    },
  })

  const resetMutation = useMutation({
    mutationFn: () => resetModelPreferences(draft.map((slot) => slot.slot)),
    onSuccess: (data) => {
      applyResponse(data)
      toast.success('Reset to default AI models', { icon: toastIcons.reset })
    },
    onError: (error) => {
      toast.error('Could not reset AI model preferences', {
        description: error instanceof Error ? error.message : 'Please try again.',
      })
    },
  })

  const busy = mutation.isPending || resetMutation.isPending || query.isLoading

  return (
    <SettingsPage title={SETTINGS_PAGES.models.text}>
      <ChatModelSettings />
      {query.isLoading && draft.length === 0 ? (
        <div className={cn(GROUPED_FORM_SURFACE_CLASS, 'px-4 py-6 text-sm text-muted-foreground')}>
          Loading model preferences…
        </div>
      ) : null}

      {query.isError ? (
        <div className={cn(GROUPED_FORM_SURFACE_CLASS, 'px-4 py-6 text-sm text-secondary-text')}>
          Could not load model preferences.
          <Button variant="ghost" size="sm" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </div>
      ) : null}

      {groups.map(({ group, slots }) => (
        <section key={group} className="space-y-3">
          <SettingsSectionTitle>{group}</SettingsSectionTitle>
          <div className={cn(GROUPED_FORM_SURFACE_CLASS, GROUPED_FORM_DIVIDER_CLASS)}>
            {slots.map((slot) => {
              const disabled = slot.hasEnableFlag && !slot.enabled
              return (
                <SettingsRow key={slot.slot} id={`settings-model-${slot.slot}`}>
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
                        disabled={busy}
                      />
                    ) : null}
                    <div className={cn(disabled && 'pointer-events-none opacity-40')}>
                      {slot.provider === 'typesafe' ? (
                        <span className="text-sm text-secondary-text">TypeSafe Jev 1.13</span>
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
                </SettingsRow>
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
          Reset to default
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={!changed || busy}
          onClick={() => mutation.mutate()}
        >
          Save changes
        </Button>
      </div>
    </SettingsPage>
  )
}
