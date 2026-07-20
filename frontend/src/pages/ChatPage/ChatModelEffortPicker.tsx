import { Popover, PopoverTrigger } from '@/components/ui/popover'
import {
  VestrySelectionMenuCascade,
  VestrySelectionMenuContent,
  VestrySelectionMenuLabel,
  VestrySelectionMenuNavRow,
  VestrySelectionMenuOption,
} from '@/components/ui/vestry-selection-menu'
import { cn } from '@/lib/utils'
import { ChevronDown } from 'lucide-react'
import { useState, type ReactNode } from 'react'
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
  /** Optional override for the trigger button (defaults to ChatInput pill). */
  trigger?: (args: {
    open: boolean
    providerLabel: string
    effortLabel: string
    showEffortBadge: boolean
  }) => ReactNode
  className?: string
  /** Accessible name for the trigger when using the default pill. */
  ariaLabel?: string
}

/**
 * Connected Model → Effort cascade menu (same UX as ChatInput).
 * GLM-5.2 exposes the full effort ladder; GLM-5.1 is Off / High only.
 */
export function ChatModelEffortPicker({
  model,
  onModelChange,
  dropUp = false,
  providers = CHAT_MODEL_PROVIDERS,
  trigger,
  className,
  ariaLabel = 'Select model',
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
        {trigger ? (
          trigger({
            open,
            providerLabel: currentProvider.label,
            effortLabel,
            showEffortBadge,
          })
        ) : (
          <button
            type="button"
            className={cn(
              'group flex h-7 items-center gap-1 rounded-full px-2',
              'text-[13px] font-normal text-zinc-500 select-none transition-colors',
              'hover:bg-zinc-100 data-[state=open]:bg-zinc-100',
              className
            )}
            aria-label={ariaLabel}
          >
            <span className="text-zinc-600">{currentProvider.label}</span>
            {showEffortBadge ? (
              <span className="font-normal text-zinc-400">{effortLabel}</span>
            ) : null}
            <ChevronDown
              size={12}
              strokeWidth={1.5}
              className={cn(
                'shrink-0 text-zinc-600 opacity-50 transition-opacity transition-transform duration-150 group-hover:opacity-100',
                open && 'rotate-180 opacity-100'
              )}
            />
          </button>
        )}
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
