import {
  VestrySelectionPill,
  type VestrySelectionPillSize,
} from '@/components/ui/VestrySelectionPill'
import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { useState } from 'react'
import {
  CHAT_MODEL_PROVIDERS,
  type ChatModelProvider,
  chatModelIdForEffort,
  chatModelIsThinking,
  chatModelReasoningEffort,
  chatReasoningEffortLabel,
  coerceEffortForProvider,
  effortOptionsForProvider,
  providerForChatModel,
} from './chatModelSelection'

type ChatModelEffortPickerProps = {
  model: string
  onModelChange: (model: string) => void
  /** Match ChatInput: open upward when the composer is docked at the bottom. */
  dropUp?: boolean
  /** Model catalog (defaults to ChatInput’s GLM 5.2 / 5.1 list). */
  providers?: ChatModelProvider[]
  className?: string
  /** Accessible name for the trigger when using the default pill. */
  ariaLabel?: string
  disabled?: boolean
  pillSize?: VestrySelectionPillSize
}

/**
 * Connected Model → Effort cascade menu (same UX as ChatInput).
 * GLM-5.2 exposes its effective Off / High / Max modes; GLM-5.1 is Off / High.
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
}: ChatModelEffortPickerProps) {
  const [open, setOpen] = useState(false)
  const [cascade, setCascade] = useState<'model' | 'effort' | null>(null)

  const currentProvider = providerForChatModel(model, providers)
  const thinking = chatModelIsThinking(model)
  const effort = chatModelReasoningEffort(model)
  const effortOptions = effortOptionsForProvider(currentProvider)
  const showEffortRow = effortOptions.length > 0
  const showEffortBadge = showEffortRow && (currentProvider.provider === 'glm' || thinking)
  const effortLabel = showEffortRow ? chatReasoningEffortLabel(effort) : ''

  const handleOpenChange = (next: boolean) => {
    setOpen(next)
    if (!next) setCascade(null)
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger asChild>
        <VestrySelectionPill
          label={currentProvider.label}
          meta={showEffortBadge ? effortLabel : undefined}
          open={open}
          size={pillSize}
          aria-label={ariaLabel}
          disabled={disabled}
          className={className}
        />
      </PopoverTrigger>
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
              {providers.map((provider) => (
                <VestrySelectionMenuOption
                  key={provider.key}
                  label={provider.label}
                  selected={currentProvider.key === provider.key}
                  onSelect={() => {
                    const nextEffort = coerceEffortForProvider(provider, effort)
                    onModelChange(chatModelIdForEffort(provider, nextEffort))
                  }}
                />
              ))}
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
  )
}
