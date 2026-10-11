import { ModelPickerPowerSlider } from '@/components/codex/model-picker/ModelPickerPowerSlider'
import { Button } from '@/components/ui/Button'
import '@/components/codex/model-picker/codex-power-slider-theme.css'
import { VestryLightDialogContent } from '@/components/ui/VestryLightDialog'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { GROUPED_FORM_SURFACE_CLASS } from '@/components/ui/grouped-form-surface'
import { Switch } from '@/components/ui/switch'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { cn } from '@/lib/utils'
import { ChatModelEffortPicker } from '@/pages/ChatPage/ChatModelEffortPicker'
import {
  CHAT_MODEL_PROVIDERS,
  type ChatModelProvider,
  chatModelIdForEffort,
  chatModelReasoningEffort,
  chatReasoningEffortLabel,
  effortOptionsForProvider,
  providerForChatModel,
} from '@/pages/ChatPage/chatModelSelection'
import {
  type ChatModelPreferences,
  useChatModelPreferences,
} from '@/pages/ChatPage/useChatModelPreferences'
import { useGetProviderCredentialStatusProviderCredentialsGet } from '@/shared/api/generated/endpoints/provider-credentials/provider-credentials'
import { PlusSignIcon, RefreshIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion, useReducedMotion } from 'motion/react'
import { useId, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { SettingsRow } from './SettingsPage'
import { SettingsRowTitle } from './SettingsRowTitle'
import { SettingsSectionTitle } from './SettingsSectionTitle'

const FILTERS = [
  { value: 'all', label: 'All' },
  { value: 'enabled', label: 'Enabled' },
  { value: 'reasoning', label: 'Reasoning' },
] as const

function modelCapabilities(model: ChatModelProvider) {
  const tokens = (value: number) =>
    value % 1_048_576 === 0
      ? `${value / 1_048_576}M`
      : value % 1024 === 0
        ? `${value / 1024}K`
        : value.toLocaleString('en-US')
  return [
    model.contextWindow && `${tokens(model.contextWindow)} context`,
    model.maxOutputTokens && `${tokens(model.maxOutputTokens)} max output`,
    model.supportsVision && 'Vision',
    effortOptionsForProvider(model).length &&
      `Reasoning · ${effortOptionsForProvider(model)
        .map((level) => level.charAt(0).toUpperCase() + level.slice(1))
        .join(' / ')}`,
  ].filter((label): label is string => typeof label === 'string')
}

export function ChatModelSettings() {
  const filterPillId = useId()
  const reducedMotion = useReducedMotion()
  const { me } = useUserAuth()
  const { preferences, updatePreferences } = useChatModelPreferences(me?.id)
  const credentials = useGetProviderCredentialStatusProviderCredentialsGet({
    query: { staleTime: 15_000 },
  })
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [addOpen, setAddOpen] = useState(false)
  const [addSearch, setAddSearch] = useState('')
  const defaultModel = providerForChatModel(preferences.defaultModeId)
  const effort = chatModelReasoningEffort(preferences.defaultModeId)
  const efforts = effortOptionsForProvider(defaultModel)
  const canEdit = Boolean(me?.id)
  const missingKey = (model: ChatModelProvider) =>
    credentials.data?.configured?.[model.provider] === false
  const save = (
    patch:
      | Partial<ChatModelPreferences>
      | ((current: ChatModelPreferences) => Partial<ChatModelPreferences>)
  ) => {
    try {
      updatePreferences(patch)
    } catch {
      toast.error('Could not save model preferences', {
        description: 'Allow local storage and try again.',
      })
    }
  }
  const setEnabled = (key: string, enabled: boolean) =>
    save((current) => ({
      enabledModelKeys: enabled
        ? [...current.enabledModelKeys, key]
        : current.enabledModelKeys.filter((value) => value !== key),
    }))
  const matchesSearch = (model: ChatModelProvider, query: string) =>
    `${model.label} ${model.provider}`.toLowerCase().includes(query.trim().toLowerCase())
  const filtered = CHAT_MODEL_PROVIDERS.filter(
    (model) =>
      matchesSearch(model, search) &&
      (filter !== 'enabled' || preferences.enabledModelKeys.includes(model.key)) &&
      (filter !== 'reasoning' || effortOptionsForProvider(model).some((value) => value !== 'off'))
  )
  const availableToAdd = CHAT_MODEL_PROVIDERS.filter(
    (model) => !preferences.enabledModelKeys.includes(model.key)
  )

  const renderCapabilities = (model: ChatModelProvider) => (
    <div className="mt-2 flex flex-wrap gap-2">
      {modelCapabilities(model).map((label) => (
        <span
          key={label}
          className="inline-flex rounded-md border border-border px-2 py-0.5 text-xs text-muted-foreground"
        >
          {label}
        </span>
      ))}
    </div>
  )

  const renderModel = (model: ChatModelProvider) => {
    const isDefault = defaultModel.key === model.key
    return (
      <div key={model.key} className="flex items-center justify-between gap-4 py-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2 text-sm text-foreground">
            {model.label}
            {isDefault && (
              <span className="rounded-md bg-surface-soft px-2 py-0.5 text-xs text-muted-foreground">
                Default
              </span>
            )}
          </div>
          {renderCapabilities(model)}
          {missingKey(model) && (
            <Link
              to="/settings/ai-providers"
              className="text-xs text-muted-foreground underline underline-offset-2"
            >
              Add API key
            </Link>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-3">
          <Switch
            aria-label={`Show ${model.label} in model picker`}
            title={isDefault ? 'The default model stays enabled' : undefined}
            checked={preferences.enabledModelKeys.includes(model.key)}
            disabled={!canEdit || isDefault}
            onCheckedChange={(enabled) => setEnabled(model.key, enabled)}
          />
        </div>
      </div>
    )
  }

  return (
    <>
      <p className="-mt-5 text-sm text-muted-foreground">
        Choose which models appear in chat, which one starts each new chat, and how hard it thinks.
      </p>
      <section className="space-y-3" aria-labelledby="chat-model-defaults-title">
        <SettingsSectionTitle id="chat-model-defaults-title">Defaults</SettingsSectionTitle>
        <div className={GROUPED_FORM_SURFACE_CLASS}>
          <SettingsRow>
            <div>
              <SettingsRowTitle as="h3" description="New chats start with this model.">
                Default model
              </SettingsRowTitle>
              {renderCapabilities(defaultModel)}
            </div>
            <ChatModelEffortPicker
              model={preferences.defaultModeId}
              providers={CHAT_MODEL_PROVIDERS}
              onModelChange={(defaultModeId) => save({ defaultModeId })}
              ariaLabel="Default model"
              disabled={!canEdit}
            />
          </SettingsRow>
          <div className="mx-4 border-t border-foreground/[0.06]" />
          <SettingsRow className="sm:grid-cols-[minmax(0,1fr)_minmax(220px,38%)]">
            <SettingsRowTitle
              as="h3"
              description="How long the model thinks before it answers. You can change it per chat."
            >
              Default effort
            </SettingsRowTitle>
            <div className="codex-power-slider-theme min-w-0 space-y-2">
              <div className="grid grid-cols-3 items-center gap-2 px-2 text-xs text-muted-foreground">
                <span>Faster</span>
                <span className="text-center text-sm font-medium text-foreground">
                  {chatReasoningEffortLabel(effort)}
                </span>
                <span className="text-right">More thorough</span>
              </div>
              <ModelPickerPowerSlider
                selectedIndex={Math.max(0, efforts.indexOf(effort))}
                optionCount={efforts.length}
                onSelect={(index) =>
                  save({
                    defaultModeId: chatModelIdForEffort(defaultModel, efforts[index]),
                  })
                }
                ariaLabel="Default effort"
                valueText={chatReasoningEffortLabel(effort)}
                disabled={!canEdit || efforts.length < 2}
              />
            </div>
          </SettingsRow>
        </div>
      </section>

      <section className="space-y-3" aria-labelledby="chat-model-picker-title">
        <div className="space-y-1">
          <SettingsSectionTitle id="chat-model-picker-title">Model picker</SettingsSectionTitle>
          <p className="text-sm text-muted-foreground">
            Choose which models show up when you start a chat.
          </p>
        </div>
        <div className={cn(GROUPED_FORM_SURFACE_CLASS, 'p-4')}>
          <div className="flex flex-wrap items-center gap-2">
            <VestrySearchInput
              label="Search models"
              placeholder="Search models"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              onClear={() => setSearch('')}
              containerClassName="min-w-40 flex-1"
            />
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              aria-label="Refresh model availability"
              title="Refresh model availability"
              disabled={credentials.isFetching}
              onClick={async () => {
                const result = await credentials.refetch()
                if (result.isError) toast.error('Could not refresh model availability')
              }}
            >
              <HugeiconsIcon
                icon={RefreshIcon}
                size={15}
                className={cn(credentials.isFetching && 'animate-spin motion-reduce:animate-none')}
                aria-hidden
              />
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!canEdit}
              onClick={() => {
                setAddSearch('')
                setAddOpen(true)
              }}
            >
              <HugeiconsIcon icon={PlusSignIcon} size={14} aria-hidden /> Add model
            </Button>
          </div>
          <div className="my-4">
            <Tabs value={filter} onValueChange={setFilter}>
              <TabsList
                aria-label="Filter models"
                className="h-auto flex-wrap justify-start gap-2 bg-transparent p-0"
              >
                {FILTERS.map((option) => (
                  <TabsTrigger
                    key={option.value}
                    value={option.value}
                    className="relative isolate h-8 rounded-full px-3.5 text-xs font-normal text-muted-foreground hover:text-foreground data-[state=active]:bg-transparent data-[state=active]:text-foreground data-[state=active]:shadow-none"
                  >
                    {filter === option.value && (
                      <motion.span
                        layoutId={filterPillId}
                        initial={false}
                        transition={{
                          duration: reducedMotion ? 0 : 0.22,
                          ease: [0.22, 1, 0.36, 1],
                        }}
                        className="pointer-events-none absolute inset-0 rounded-full bg-surface-soft"
                        aria-hidden="true"
                      />
                    )}
                    <span className="relative">{option.label}</span>
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          </div>
          {credentials.isError && (
            <output className="mb-3 block text-xs text-muted-foreground">
              Could not check API keys. Refresh to try again.
            </output>
          )}
          <div className="space-y-3">{filtered.map(renderModel)}</div>
          {filtered.length === 0 && (
            <p className="py-8 text-center text-sm text-muted-foreground">
              No models match your search.
            </p>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          Saved automatically for this account on this device. The default model stays enabled.
        </p>
      </section>

      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <VestryLightDialogContent className="max-w-md p-5">
          <DialogHeader>
            <DialogTitle>Add model</DialogTitle>
            <DialogDescription>Add a supported model to your chat picker.</DialogDescription>
          </DialogHeader>
          <VestrySearchInput
            label="Search available models"
            placeholder="Search available models"
            value={addSearch}
            onChange={(event) => setAddSearch(event.target.value)}
            containerClassName="my-4"
          />
          {availableToAdd
            .filter((model) => matchesSearch(model, addSearch))
            .map((model) => (
              <div key={model.key} className="flex items-center justify-between gap-3 py-3">
                <div>
                  <p className="text-sm">{model.label}</p>
                  {renderCapabilities(model)}
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  aria-label={`Add ${model.label}`}
                  onClick={() => setEnabled(model.key, true)}
                >
                  Add
                </Button>
              </div>
            ))}
          {availableToAdd.length === 0 ? (
            <p className="py-3 text-sm text-muted-foreground">
              All supported models are already in your picker.
            </p>
          ) : (
            !availableToAdd.some((model) => matchesSearch(model, addSearch)) && (
              <p className="py-3 text-sm text-muted-foreground">No models match your search.</p>
            )
          )}
        </VestryLightDialogContent>
      </Dialog>
    </>
  )
}
