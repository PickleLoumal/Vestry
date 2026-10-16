import { useNavigationState } from '@/components/layout/NavigationState'
import { SETTINGS_PAGES, SETTINGS_FIELDS as fields } from '@/components/layout/settingsNavigation'
import { SettingsPage, SettingsRow } from '@/components/settings/SettingsPage'
import { SettingsRowTitle } from '@/components/settings/SettingsRowTitle'
import { SettingsSectionTitle } from '@/components/settings/SettingsSectionTitle'
import {
  suggestionSettingsDraft,
  suggestionSettingsQueryOptions,
} from '@/components/settings/suggestionSettings'
import { Button } from '@/components/ui/Button'
import {
  GROUPED_FORM_BORDER_CLASS,
  GROUPED_FORM_DIVIDER_CLASS,
  GROUPED_FORM_SURFACE_CLASS,
} from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { VestrySelection } from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import { SETTINGS_MODEL_PROVIDERS } from '@/pages/ChatPage/chatModelSelection'
import { customFetch } from '@/shared/api'
import {
  type AiBrowserIcon,
  BookOpen02Icon,
  Chatting01Icon,
  Coins01Icon,
  Globe02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { toast } from 'sonner'

type SuggestionSettings = Required<import('@/shared/api/generated/model').SuggestionSettings>
type Source = SuggestionSettings['sources'][number]
const sourceOptions: {
  id: Source
  label: string
  description: string
  icon: typeof AiBrowserIcon
}[] = [
  {
    id: 'ledger',
    icon: Coins01Icon,
    label: fields.ledger.text,
    description: 'Use your accounts, transactions, budgets, goals and commitments.',
  },
  {
    id: 'conversations',
    icon: Chatting01Icon,
    label: fields.conversations.text,
    description: 'Follow up on your recent questions and interests.',
  },
  {
    id: 'memory',
    icon: BookOpen02Icon,
    label: fields.memorySource.text,
    description: 'Use saved knowledge and personal preferences.',
  },
  {
    id: 'web',
    icon: Globe02Icon,
    label: fields.web.text,
    description: 'Look up public information relevant to your suggestions.',
  },
]
const frequencies = [
  [0, 'Manual only'],
  [1, 'Every hour'],
  [6, 'Every 6 hours'],
  [12, 'Every 12 hours'],
  [24, 'Daily'],
  [72, 'Every 3 days'],
  [168, 'Weekly'],
] as const

export function SuggestedPromptsSettingsPage() {
  const { me } = useUserAuth()
  const client = useQueryClient()
  const options = suggestionSettingsQueryOptions(me?.id ?? null)
  const key = options.queryKey
  const query = useQuery(options)
  const [draft, setDraft] = useNavigationState<SuggestionSettings | null>(
    'suggestions:draft',
    () => (query.data ? suggestionSettingsDraft(query.data) : null)
  )
  const [savedKey, setSavedKey] = useNavigationState('suggestions:savedKey', () =>
    JSON.stringify(query.data ? suggestionSettingsDraft(query.data) : null)
  )
  useEffect(() => {
    if (!query.data || JSON.stringify(draft) !== savedKey) return
    const next = suggestionSettingsDraft(query.data)
    if (JSON.stringify(next) === savedKey) return
    setDraft(next)
    setSavedKey(JSON.stringify(next))
  }, [query.data, draft, savedKey, setDraft, setSavedKey])
  const projection = useQuery({
    queryKey: ['chat-suggestions', me?.id],
    queryFn: () =>
      customFetch<import('@/shared/api/generated/model').ChatSuggestionsResponse>(
        '/chat-suggestions'
      ),
    enabled: Boolean(me),
    refetchInterval: (q) => (q.state.data?.updating ? 2000 : false),
  })
  const save = useMutation({
    mutationFn: () =>
      customFetch<SuggestionSettings>('/chat-suggestions/settings', { method: 'PUT', body: draft }),
    onSuccess: (data) => {
      const next = suggestionSettingsDraft(data)
      setDraft(next)
      setSavedKey(JSON.stringify(next))
      client.setQueryData(key, data)
      void client.invalidateQueries({ queryKey: ['agents', 'model-preferences'] })
      void client.invalidateQueries({ queryKey: ['chat-suggestions', me?.id] })
      toast.success('Suggested prompt settings saved')
    },
  })
  const update = useMutation({
    mutationFn: async () => {
      if (changed) await save.mutateAsync()
      return customFetch('/chat-suggestions/refresh', { method: 'POST' })
    },
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['chat-suggestions', me?.id] })
    },
  })
  const changed = JSON.stringify(draft) !== JSON.stringify(query.data)
  const busy = save.isPending || update.isPending
  const error = query.error ?? save.error ?? update.error
  return (
    <SettingsPage title={SETTINGS_PAGES.suggestions.text}>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error.message}{' '}
          <Button variant="ghost" onClick={() => void query.refetch()}>
            Retry
          </Button>
        </p>
      )}
      {query.isPending && !draft && (
        <p className="text-sm text-muted-foreground">Loading settings…</p>
      )}
      {draft && (
        <>
          <section className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
            <SettingsRow id={fields.suggestions.id}>
              <SettingsRowTitle description="Prepare suggested prompts while Vestry is open and online.">
                {fields.suggestions.text}
              </SettingsRowTitle>
              <Switch
                aria-label="Enable suggested prompts"
                checked={draft.enabled}
                onCheckedChange={(enabled) => setDraft({ ...draft, enabled })}
                disabled={busy}
              />
            </SettingsRow>
            <SettingsRow id={fields.suggestionModel.id}>
              <SettingsRowTitle>{fields.suggestionModel.text}</SettingsRowTitle>
              <ChatModelEffortPicker
                model={draft.model_mode}
                providers={SETTINGS_MODEL_PROVIDERS}
                ariaLabel="Suggested prompts model"
                disabled={busy}
                onModelChange={(modelMode) => setDraft({ ...draft, model_mode: modelMode })}
              />
            </SettingsRow>
            <SettingsRow id={fields.frequency.id}>
              <SettingsRowTitle description="Automatic updates run while Vestry is open and online.">
                {fields.frequency.text}
              </SettingsRowTitle>
              <VestrySelection
                value={String(draft.interval_hours)}
                onValueChange={(value) =>
                  setDraft({
                    ...draft,
                    interval_hours: Number(value) as SuggestionSettings['interval_hours'],
                  })
                }
                options={frequencies.map(([value, label]) => ({ value: String(value), label }))}
                ariaLabel="Update frequency"
                triggerClassName="h-8 w-[9.25rem] shrink-0 rounded-[9px] px-2.5"
                disabled={busy}
              />
            </SettingsRow>
          </section>
          <section className="space-y-3">
            <SettingsSectionTitle>Include content from</SettingsSectionTitle>
            <div className={`${GROUPED_FORM_SURFACE_CLASS} ${GROUPED_FORM_DIVIDER_CLASS}`}>
              {sourceOptions.map(({ id, label, description, icon }) => (
                <SettingsRow key={id} id={`settings-source-${id}`}>
                  <SettingsRowTitle
                    description={description}
                    icon={<HugeiconsIcon icon={icon} size={16} strokeWidth={1.6} />}
                  >
                    {label}
                  </SettingsRowTitle>
                  <Switch
                    aria-label={label}
                    className="focus-visible:ring-0 focus-visible:ring-offset-0"
                    checked={draft.sources.includes(id)}
                    disabled={busy}
                    onCheckedChange={(checked) =>
                      setDraft({
                        ...draft,
                        sources: checked
                          ? [...draft.sources, id]
                          : draft.sources.filter((source) => source !== id),
                      })
                    }
                  />
                </SettingsRow>
              ))}
            </div>
          </section>
          <section id={fields.prompt.id} tabIndex={-1} className="settings-target space-y-3">
            <SettingsSectionTitle>
              <label htmlFor="suggestion-prompt">{fields.prompt.text}</label>
            </SettingsSectionTitle>
            <Textarea
              id="suggestion-prompt"
              value={draft.prompt}
              onChange={(e) => setDraft({ ...draft, prompt: e.target.value })}
              rows={10}
              className={`${GROUPED_FORM_BORDER_CLASS} vestry-type-normal overflow-y-auto overscroll-contain p-4 focus-visible:ring-0 focus-visible:ring-offset-0`}
              maxLength={12000}
              disabled={busy}
            />
          </section>
          <div
            id={fields.update.id}
            tabIndex={-1}
            className="settings-target flex flex-wrap items-center justify-between gap-3"
          >
            <span className="text-sm text-muted-foreground">
              {projection.data?.updating
                ? 'Waiting or updating…'
                : projection.data?.status === 'unavailable'
                  ? 'Update failed. Try again.'
                  : projection.data?.generated_at
                    ? `Updated ${new Date(projection.data.generated_at).toLocaleString()}`
                    : 'No suggestions yet'}
            </span>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                disabled={
                  busy ||
                  !draft.enabled ||
                  !draft.prompt.trim() ||
                  !draft.sources.length ||
                  projection.data?.updating
                }
                onClick={() => update.mutate()}
              >
                {update.isPending ? 'Updating…' : changed ? 'Save and update' : fields.update.text}
              </Button>
              <Button
                size="sm"
                disabled={busy || !changed || !draft.prompt.trim() || !draft.sources.length}
                onClick={() => save.mutate()}
              >
                Save changes
              </Button>
            </div>
          </div>
        </>
      )}
    </SettingsPage>
  )
}
