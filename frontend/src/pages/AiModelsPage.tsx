import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { ArrowDown01Icon } from '@/components/common/sharpArrowIcons'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { Button } from '@/components/ui/Button'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Switch } from '@/components/ui/switch'
import {
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { customFetch } from '@/shared/api'
import { AiBrowserIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { toast } from 'sonner'

type ModelOption = {
  provider: 'xai' | 'gemini' | 'glm'
  model: string
  label: string
  key: string
}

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
}

type ModelPreferencesResponse = {
  version: number
  options: ModelOption[]
  slots: ModelSlotApi[]
}

type DraftSlot = {
  slot: string
  provider: 'xai' | 'gemini' | 'glm'
  model: string
  enabled: boolean
  hasEnableFlag: boolean
  title: string
  description: string
  group: string
  allowedKeys: string[]
}

const QUERY_KEY = ['agents', 'model-preferences'] as const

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
        enabled: slot.hasEnableFlag ? slot.enabled : null,
      })),
    },
  })
}

function toDraft(slots: ModelSlotApi[]): DraftSlot[] {
  return slots.map((slot) => ({
    slot: slot.slot,
    provider: slot.provider,
    model: slot.model,
    enabled: slot.enabled,
    hasEnableFlag: slot.has_enable_flag,
    title: slot.title,
    description: slot.description,
    group: slot.group,
    allowedKeys: slot.allowed_keys,
  }))
}

function draftKey(slots: DraftSlot[]): string {
  return JSON.stringify(
    slots.map((slot) => ({
      slot: slot.slot,
      provider: slot.provider,
      model: slot.model,
      enabled: slot.enabled,
    }))
  )
}

function ModelSlotPicker({
  label,
  valueKey,
  options,
  disabled,
  onSelect,
}: {
  label: string
  valueKey: string
  options: ModelOption[]
  disabled?: boolean
  onSelect: (option: ModelOption) => void
}) {
  const [open, setOpen] = useState(false)
  const selected = options.find((option) => option.key === valueKey)
  const selectedLabel = selected?.label ?? 'Select model'

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={`Model for ${label}: ${selectedLabel}`}
          className="group inline-flex h-8 max-w-[260px] items-center justify-end text-[12px] font-medium tracking-[-0.01em] text-zinc-700 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-40"
        >
          <span className="flex h-6 min-w-0 max-w-full items-center gap-1.5 rounded-[8px] px-2 transition-colors group-hover:bg-zinc-100/90 group-focus-visible:ring-2 group-focus-visible:ring-zinc-300">
            <span className="min-w-0 truncate">{selectedLabel}</span>
            <HugeiconsIcon
              icon={ArrowDown01Icon}
              size={13}
              strokeWidth={1.7}
              className="shrink-0 text-zinc-400"
              aria-hidden
            />
          </span>
        </button>
      </PopoverTrigger>
      <VestrySelectionMenuContent align="end" side="bottom" sideOffset={6} className="w-[240px]">
        <VestrySelectionMenuLabel>Model</VestrySelectionMenuLabel>
        {options.map((option) => (
          <VestrySelectionMenuOption
            key={option.key}
            label={option.label}
            selected={option.key === valueKey}
            onSelect={() => {
              onSelect(option)
              setOpen(false)
            }}
          />
        ))}
      </VestrySelectionMenuContent>
    </Popover>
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

  const optionsByKey = useMemo(() => {
    const map = new Map<string, ModelOption>()
    for (const option of query.data?.options ?? []) {
      map.set(option.key, option)
    }
    return map
  }, [query.data?.options])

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
            <p className="mt-2 max-w-xl text-sm leading-6 text-zinc-500">
              Choose which model powers each Vestry feature. Provider keys stay on the AI providers
              page.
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
                  const allowed = slot.allowedKeys
                    .map((key) => optionsByKey.get(key))
                    .filter((option): option is ModelOption => Boolean(option))
                  const valueKey = `${slot.provider}:${slot.model}`
                  return (
                    <div
                      key={slot.slot}
                      className="grid min-h-20 gap-4 p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-8"
                    >
                      <div>
                        <SettingsRowTitle as="h3">{slot.title}</SettingsRowTitle>
                        <p className="mt-1 max-w-2xl text-sm leading-6 text-zinc-500">
                          {slot.description}
                        </p>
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
                        <ModelSlotPicker
                          label={slot.title}
                          valueKey={valueKey}
                          options={allowed}
                          disabled={slot.hasEnableFlag && !slot.enabled}
                          onSelect={(option) =>
                            setDraft((current) =>
                              current.map((row) =>
                                row.slot === slot.slot
                                  ? {
                                      ...row,
                                      provider: option.provider,
                                      model: option.model,
                                    }
                                  : row
                              )
                            )
                          }
                        />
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
