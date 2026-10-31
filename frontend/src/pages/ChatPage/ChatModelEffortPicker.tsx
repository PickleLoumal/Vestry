import {
  CHATGPT_USAGE_URL,
  chatGPTErrorMessage,
  useChatGPTModels,
} from '@/components/settings/useChatGPTConnection'
import {
  VestrySelectionPill,
  type VestrySelectionPillSize,
} from '@/components/ui/VestrySelectionPill'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { useGetProviderCredentialStatusProviderCredentialsGet } from '@/shared/api/generated/endpoints/provider-credentials/provider-credentials'
import { useEffect, useRef, useState } from 'react'
import {
  CHAT_MODEL_PROVIDERS,
  type ChatModelProvider,
  chatModelIdForEffort,
  chatModelReasoningEffort,
  chatReasoningEffortLabel,
  coerceEffortForProvider,
  effortOptionsForProvider,
  providerForChatModel,
  withChatGPTModels,
} from './chatModelSelection'

type ChatModelEffortPickerProps = {
  model: string
  onModelChange: (model: string) => void
  /** Match ChatInput: open upward when the composer is docked at the bottom. */
  dropUp?: boolean
  /** Model catalog (defaults to the complete shared catalog). */
  providers?: ChatModelProvider[]
  className?: string
  /** Accessible name for the trigger when using the default pill. */
  ariaLabel?: string
  disabled?: boolean
  pillSize?: VestrySelectionPillSize
  /** Only the chat composer owns the window-level keyboard shortcut. */
  enableShortcut?: boolean
}

/**
 * Connected Model → Effort cascade menu (same UX as ChatInput).
 * Providers expose their supported Off / High / Max modes from one catalog.
 */
export function ChatModelEffortPicker({
  model,
  onModelChange,
  dropUp = false,
  providers = CHAT_MODEL_PROVIDERS,
  className,
  ariaLabel = 'Select model',
  disabled = false,
  pillSize = 'default',
  enableShortcut = false,
}: ChatModelEffortPickerProps) {
  const [open, setOpen] = useState(false)
  const [cascade, setCascade] = useState<'model' | 'effort' | null>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!enableShortcut || disabled) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.defaultPrevented ||
        event.isComposing ||
        event.repeat ||
        !event.ctrlKey ||
        !event.shiftKey ||
        event.metaKey ||
        event.altKey ||
        event.key.toLowerCase() !== 'm'
      )
        return
      event.preventDefault()
      triggerRef.current?.focus()
      triggerRef.current?.click()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [disabled, enableShortcut])

  // Catalog presence is not availability: the runtime binds the actor's
  // stored credentials with no env fallback, so a provider without a stored
  // key cannot run. Gate options on the same credential status the runtime
  // resolves from, and refresh it when the menu opens.
  const credentialStatus = useGetProviderCredentialStatusProviderCredentialsGet({
    query: { staleTime: 15_000 },
  })
  const managed = credentialStatus.data?.mode === 'managed'
  const configured = managed ? credentialStatus.data?.available : credentialStatus.data?.configured
  const chatGPTModels = useChatGPTModels()
  const providerHasKey = (provider: ChatModelProvider): boolean =>
    managed
      ? credentialStatus.data?.models?.[
          provider.provider === 'chatgpt' ? 'openai' : provider.provider
        ]?.includes(provider.providerModel) === true
      : provider.provider === 'chatgpt'
        ? configured?.chatgpt === true &&
          chatGPTModels.data?.models.some((model) => model.id === provider.providerModel) === true
        : configured?.[provider.provider] === true
  const catalog = managed
    ? providers.filter((provider) => provider.provider !== 'chatgpt')
    : [...withChatGPTModels(providers, chatGPTModels.data?.models)]
  const savedProvider = providerForChatModel(model)
  if (
    savedProvider.provider === 'chatgpt' &&
    !catalog.some((item) => item.key === savedProvider.key)
  ) {
    catalog.push(savedProvider)
  }
  const currentProvider = catalog.find((item) => item.key === savedProvider.key) ?? savedProvider
  // One visible option per GPT model. New choices prefer an available
  // subscription; the active model keeps its existing credential identity.
  const groups = new Map<string, ChatModelProvider[]>()
  for (const provider of catalog) {
    const key = ['openai', 'chatgpt'].includes(provider.provider)
      ? `gpt:${provider.providerModel}`
      : provider.key
    const group = groups.get(key) ?? []
    group.push(provider)
    groups.set(key, group)
  }
  const modelChoices = [...groups.values()].map(
    (group) =>
      group.find((provider) => provider.key === currentProvider.key) ??
      group.find((provider) => provider.provider === 'chatgpt' && providerHasKey(provider)) ??
      group.find(providerHasKey) ??
      group[0]
  )
  const effort = chatModelReasoningEffort(model)
  const effortOptions = effortOptionsForProvider(currentProvider)
  const showEffortRow = effortOptions.length > 0
  const showEffortBadge = showEffortRow
  const effortLabel = showEffortRow ? chatReasoningEffortLabel(effort) : ''

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next) setCascade(null)
    if (next && credentialStatus.isStale) void credentialStatus.refetch()
    if (next && configured?.chatgpt && chatGPTModels.isStale) void chatGPTModels.refetch()
  }

  return (
    <>
      <Popover open={open} onOpenChange={handleOpenChange}>
        <Tooltip triggerPopupOpen={open}>
          <TooltipTrigger asChild>
            <PopoverTrigger asChild>
              <VestrySelectionPill
                ref={triggerRef}
                label={currentProvider.label}
                meta={showEffortBadge ? effortLabel : undefined}
                open={open}
                size={pillSize}
                aria-label={ariaLabel}
                aria-keyshortcuts={enableShortcut ? 'Control+Shift+M' : undefined}
                disabled={disabled}
                className={cn(
                  'hover:bg-control-hover [&>span:first-child]:text-foreground',
                  open && 'bg-control-hover',
                  className
                )}
              />
            </PopoverTrigger>
          </TooltipTrigger>
          {!open && (
            <TooltipContent
              side="top"
              className="mb-0.5"
              shortcut={enableShortcut ? '⌃⇧M' : undefined}
            >
              Select model and effort
            </TooltipContent>
          )}
        </Tooltip>
        <VestrySelectionMenuContent
          align="end"
          side={dropUp ? 'top' : 'bottom'}
          sideOffset={8}
          className="w-[200px] overflow-visible pt-1 pb-1"
        >
          <div className="relative flex flex-col">
            <VestrySelectionMenuNavRow
              label="Model"
              value={currentProvider.label}
              active={cascade === 'model'}
              onSelect={() => setCascade((current) => (current === 'model' ? null : 'model'))}
            />
            {showEffortRow ? (
              <VestrySelectionMenuNavRow
                label="Effort"
                value={effortLabel}
                active={cascade === 'effort'}
                onSelect={() => setCascade((current) => (current === 'effort' ? null : 'effort'))}
              />
            ) : null}

            {cascade === 'model' ? (
              <VestrySelectionMenuCascade side="right" style={{ top: 0 }}>
                <VestrySelectionMenuLabel>Model</VestrySelectionMenuLabel>
                {modelChoices.map((provider) => {
                  const hasKey = providerHasKey(provider)
                  return (
                    <VestrySelectionMenuOption
                      key={provider.key}
                      label={provider.label}
                      selected={currentProvider.key === provider.key}
                      disabled={!hasKey}
                      className={hasKey ? undefined : 'pointer-events-none text-subtle'}
                      onSelect={() => {
                        const nextEffort = coerceEffortForProvider(provider, effort)
                        onModelChange(chatModelIdForEffort(provider, nextEffort))
                      }}
                    />
                  )
                })}
                {chatGPTModels.isError && (
                  <div role="alert" className="max-w-64 px-2 py-1 text-xs text-muted-foreground">
                    {chatGPTErrorMessage(chatGPTModels.error)}{' '}
                    <button
                      type="button"
                      className="underline"
                      onClick={() => void chatGPTModels.refetch()}
                    >
                      Retry
                    </button>
                  </div>
                )}
              </VestrySelectionMenuCascade>
            ) : null}

            {showEffortRow && cascade === 'effort' ? (
              <VestrySelectionMenuCascade side="right" style={{ top: 32 }}>
                <VestrySelectionMenuLabel>Effort</VestrySelectionMenuLabel>
                {effortOptions.map((option) => (
                  <VestrySelectionMenuOption
                    key={option}
                    label={chatReasoningEffortLabel(option)}
                    selected={effort === option}
                    onSelect={() => {
                      onModelChange(chatModelIdForEffort(currentProvider, option))
                    }}
                  />
                ))}
              </VestrySelectionMenuCascade>
            ) : null}
          </div>
        </VestrySelectionMenuContent>
      </Popover>
      {!managed && currentProvider.provider === 'chatgpt' && (
        <span className="inline-flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
          Using ChatGPT plan
          <a
            href={CHATGPT_USAGE_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2"
          >
            Manage usage
          </a>
        </span>
      )}
    </>
  )
}
