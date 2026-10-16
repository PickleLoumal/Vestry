import type { ChatQueueingPreference } from '@/components/chat/chatTurnQueue'
import { ArrowUp02Icon } from '@/components/common/sharpArrowIcons'
import { IconSwapPair } from '@/components/ui/icon-swap'
import { RunningSpinner } from '@/components/ui/spinner'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { cn } from '@/lib/utils'
import { HugeiconsIcon } from '@hugeicons/react'
import '@/components/ui/press-feedback.css'

interface TurnSubmitButtonProps {
  isProcessing: boolean
  canSend: boolean
  hasDraft: boolean
  blockedReason?: string
  uploading?: boolean
  interruptPending: boolean
  queueingPreference: ChatQueueingPreference
  onSend: () => void
  onStop?: () => void
}

export function TurnSubmitButton({
  isProcessing,
  canSend,
  hasDraft,
  blockedReason,
  uploading = false,
  interruptPending,
  queueingPreference,
  onSend,
  onStop,
}: TurnSubmitButtonProps) {
  const activeTurn = isProcessing && Boolean(onStop)
  const stopping = activeTurn && !hasDraft
  const enabled = stopping ? !interruptPending : canSend
  const sendLabel = activeTurn
    ? { queue: 'Queue message', steer: 'Steer active turn' }[queueingPreference]
    : 'Send message'
  const label = stopping ? 'Stop generation' : sendLabel

  const sendIcon = ArrowUp02Icon
  const primaryButton = (
    <button
      type="button"
      onClick={stopping ? onStop : onSend}
      disabled={!enabled}
      className={cn(
        'vestry-press-feedback group flex size-7 items-center justify-center rounded-full text-inverse-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background',
        enabled || stopping
          ? 'bg-inverse hover:bg-inverse/90'
          : 'cursor-not-allowed bg-zinc-400 dark:bg-disabled',
        stopping && interruptPending && 'cursor-wait'
      )}
      aria-label={label}
      aria-busy={(stopping && interruptPending) || uploading || undefined}
    >
      <IconSwapPair
        state={stopping ? 'b' : 'a'}
        iconA={
          uploading ? (
            <RunningSpinner />
          ) : (
            <HugeiconsIcon
              icon={sendIcon}
              size={20}
              strokeWidth={1.6}
              aria-hidden
              className={cn(
                'transition-opacity',
                enabled ? 'opacity-90 group-hover:opacity-100' : 'opacity-100'
              )}
            />
          )
        }
        iconB={
          <span className="flex size-5 items-center justify-center" aria-hidden>
            <span className="block size-2.5 shrink-0 rounded-[2px] bg-background" />
          </span>
        }
      />
    </button>
  )
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <span className="inline-flex">{primaryButton}</span>
        </TooltipTrigger>
        <TooltipContent side="top">
          {!stopping && blockedReason ? blockedReason : label}
        </TooltipContent>
      </Tooltip>
    </>
  )
}
